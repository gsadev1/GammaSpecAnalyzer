# core/device_interface.py 
import re
import time
import threading
import datetime
import pandas as pd

UNSUPPORTED_ZERO_MSG = (
    "Radiacode Zero is not supported at the moment.\n\n"
    "Its EPS100 plastic scintillator is designed for high-range dosimetry "
    "rather than gamma spectroscopy. ^_^)/"
)

def is_radiacode_zero(text: str) -> bool:
    """Matches Radiacode Zero names/serials ('Zero' or internal model prefix 'RC-410')."""
    if not text:
        return False
    return bool(re.search(r"\bzero\b|\b(?:rc|radiacode)[\s\-_]*410\b", str(text), re.IGNORECASE))

def _install_databuf_patch():
    """Patches radiacode 0.4.0's DATA_BUF decoder for RC-110 / FW 4.15+ record layouts (PyInstaller-safe)."""
    try:
        import struct
        import radiacode.radiacode as rc_mod
        import radiacode.decoders.databuf as db_mod

        orig_decode = db_mod.decode_VS_DATA_BUF
        if getattr(orig_decode, '_gammaspec_patched', False):
            return

        last_diag_ts = [0.0]

        def _looks_like_next_record(buf_bytes, offset, expected_seq, ref_ts):
            if offset == len(buf_bytes):
                return True
            if offset + 7 > len(buf_bytes):
                return False
            b_seq, b_eid, b_gid, b_ts = struct.unpack_from('<BBBi', buf_bytes, offset)
            if b_seq != expected_seq:
                return False
            if not ((b_eid == 0 and 0 <= b_gid <= 9) or (b_eid == 1 and 1 <= b_gid <= 3)):
                return False
            return ref_ts is None or abs(b_ts - ref_ts) <= 60000

        def _decode_rc110(br, base_time, ignore_errors=True):
            ret = []
            next_seq = None
            last_ts = None
            prev_hdr = None
            stop_reason = None

            while br.size() >= 7:
                before_bytes = br.data()
                seq, eid, gid, ts_offset = br.unpack('<BBBi')
                dt = base_time + datetime.timedelta(milliseconds=ts_offset * 10)
                is_valid_header = (eid == 0 and 0 <= gid <= 9) or (eid == 1 and 1 <= gid <= 3)

                if next_seq is not None and next_seq != seq:
                    if not is_valid_header:
                        if stop_reason is None:
                            stop_reason = (
                                f'seq jump at eid={eid} gid={gid} after prev={prev_hdr} '
                                f'(expect {next_seq}, got {seq}, rem={br.size()}B, '
                                f'hex={before_bytes[:16].hex(" ")})'
                            )
                        if not ignore_errors:
                            print(f'DATA_BUF {stop_reason}')

                        # Resync forward to expected next_seq + valid header so trailing RareData is not lost
                        resync_off = None
                        for off in range(1, len(before_bytes) - 6):
                            if _looks_like_next_record(before_bytes, off, next_seq, last_ts):
                                resync_off = off
                                break
                        if resync_off is not None:
                            br = type(br)(before_bytes[resync_off:])
                            continue
                        break

                next_seq = (seq + 1) % 256
                last_ts = ts_offset
                prev_hdr = (eid, gid)
                try:
                    if eid == 0 and gid == 0:  # GRP_RealTimeData (16 B on RC-110 / FW 4.15+)
                        count_rate, dose_rate, count_rate_err, dose_rate_err, flags, rt_flags = br.unpack('<ffHHHH')
                        ret.append(
                            db_mod.RealTimeData(
                                dt=dt,
                                count_rate=count_rate,
                                count_rate_err=count_rate_err / 10,
                                dose_rate=dose_rate,
                                dose_rate_err=dose_rate_err / 10,
                                flags=flags,
                                real_time_flags=rt_flags,
                            )
                        )
                    elif eid == 0 and gid == 1:  # GRP_RawData (8 B)
                        count_rate, dose_rate = br.unpack('<ff')
                        ret.append(db_mod.RawData(dt=dt, count_rate=count_rate, dose_rate=dose_rate))
                    elif eid == 0 and gid == 2:  # GRP_DoseRateDB (16 B)
                        count, count_rate, dose_rate, dose_rate_err, flags = br.unpack('<IffHH')
                        ret.append(
                            db_mod.DoseRateDB(
                                dt=dt,
                                count=count,
                                count_rate=count_rate,
                                dose_rate=dose_rate,
                                dose_rate_err=dose_rate_err / 10,
                                flags=flags,
                            )
                        )
                    elif eid == 0 and gid == 3:  # GRP_RareData (14 B)
                        duration, dose, temperature, charge_level, flags = br.unpack('<IfHHH')
                        ret.append(
                            db_mod.RareData(
                                dt=dt,
                                duration=duration,
                                dose=dose,
                                temperature=(temperature - 2000) / 100,
                                charge_level=charge_level / 100,
                                flags=flags,
                            )
                        )
                    elif eid == 0 and gid == 4:  # GRP_DoseCounter (6 B on RC-110 / FW 4.15+)
                        br.unpack('<IH')
                    elif eid == 0 and gid == 5:  # GRP_MeasData (19 B on RC-110 / FW 4.15+)
                        br.unpack('<ffHHHBBBH')
                    elif eid == 0 and gid == 6:  # GRP_AccelData (6 B)
                        br.unpack('<HHH')
                    elif eid == 0 and gid == 7:  # GRP_Event (4 B base + optional CHN_EventChnMsk channels)
                        event, event_chn_msk, flags = br.unpack('<BBH')
                        rem_bytes = br.data()
                        # Trailing channel sizes: CountRate(4), CountRateErr(2), DoseRate(4),
                        # DoseRateErr(2), Duration(4), Dose(4), Temperature(2), ChargeLevel(2)
                        mask_sizes = (4, 2, 4, 2, 4, 4, 2, 2)
                        mask_extra = sum(sz for bit, sz in enumerate(mask_sizes) if (event_chn_msk & (1 << bit)))

                        chosen_extra = None
                        for cand in (mask_extra, 24, 0):
                            if cand <= len(rem_bytes) and _looks_like_next_record(rem_bytes, cand, next_seq, last_ts):
                                chosen_extra = cand
                                break
                        if chosen_extra is None:
                            chosen_extra = mask_extra if mask_extra <= len(rem_bytes) else 0
                        if chosen_extra > 0:
                            br.unpack(f'<{chosen_extra}x')

                        try:
                            ev_id = db_mod.EventId(event)
                        except ValueError:
                            ev_id = event
                        ret.append(
                            db_mod.Event(
                                dt=dt,
                                event=ev_id,
                                event_param1=event_chn_msk,
                                flags=flags,
                            )
                        )
                    elif eid == 0 and gid == 8:  # GRP_RawCountRate (6 B)
                        br.unpack('<fH')
                    elif eid == 0 and gid == 9:  # GRP_RawDoseRate (6 B)
                        br.unpack('<fH')
                    elif eid == 1 and gid == 1:
                        samples_num, _ = br.unpack('<HI')
                        br.unpack(f'<{8 * samples_num}x')
                    elif eid == 1 and gid == 2:
                        samples_num, _ = br.unpack('<HI')
                        br.unpack(f'<{16 * samples_num}x')
                    elif eid == 1 and gid == 3:
                        samples_num, _ = br.unpack('<HI')
                        br.unpack(f'<{14 * samples_num}x')
                    else:
                        if stop_reason is None:
                            stop_reason = f'unknown eid={eid} gid={gid} after prev={prev_hdr} (rem={br.size()}B)'
                        if not ignore_errors:
                            print(f'DATA_BUF {stop_reason}')
                        break
                except ValueError as e:
                    if stop_reason is None:
                        stop_reason = f'unpack error at eid={eid} gid={gid} ({e}, rem={br.size()}B)'
                    if not ignore_errors:
                        raise e
                    break

            return ret, stop_reason, br.size()

        def _smart_decode(br, base_time, ignore_errors=True):
            raw = br.data()
            res_patched, stop_reason, rem_patched = _decode_rc110(br, base_time, ignore_errors=ignore_errors)

            if stop_reason and (time.monotonic() - last_diag_ts[0]) >= 30.0:
                last_diag_ts[0] = time.monotonic()
                print(f"DATA_BUF partial decode notice: {stop_reason}")

            if rem_patched < 7:
                return res_patched

            # Fallback for older firmware / models using 15-byte RealTimeData (<ffHHHB)
            try:
                buf_orig = type(br)(raw)
                res_orig = orig_decode(buf_orig, base_time, ignore_errors=ignore_errors)
                if buf_orig.size() < rem_patched:
                    return res_orig
            except ValueError:
                pass

            return res_patched

        _smart_decode._gammaspec_patched = True
        db_mod.decode_VS_DATA_BUF = _smart_decode
        rc_mod.decode_VS_DATA_BUF = _smart_decode
    except Exception as e:
        print(f"DATA_BUF Patch Notice: {e}")

IMPORT_ERROR_MSG = ""
VSFR = None
try:
    from radiacode import RadiaCode
    try:
        from radiacode.types import VSFR
    except ImportError:
        from radiacode.radiacode import VSFR
    HAS_RADIACODE = True  
    
except Exception as e:
    HAS_RADIACODE = False
    IMPORT_ERROR_MSG = f"{type(e).__name__}: {str(e)}"
    
if HAS_RADIACODE:
    _install_databuf_patch()

class DetectorBridge:
    def __init__(self):
        self.device = None
        self._io_lock = threading.RLock()
        self._conn_token = 0
        self.is_connected = False
        self.connection_type = None
        self._last_temp_poll = 0.0
        self._telemetry_fail_count = 0
        self._telemetry_cache = {
            'temperature': None,
            'battery': None,
            'accumulated_dose': None,
            'dose_duration': None,
            'rare_flags': None,
            'cps_err_pct': None,
            'dose_rate_err_pct': None,
        }

    def _release_usb_resources(self):
        """Deep kernel release of USB endpoints to prevent WinUSB [Errno 13] Access Denied locks."""
        if self.device is not None:
            try:
                import usb.util
                conn = getattr(self.device, '_connection', self.device)
                dev = getattr(conn, '_dev', getattr(self.device, '_dev', None))
                if dev is not None:
                    usb.util.dispose_resources(dev)
            except Exception:
                pass
        self.device = None
        self.is_connected = False

    def connect_usb(self):
        """Attempts to connect to the Radiacode via USB."""
        with self._io_lock:
            self.disconnect()
            if not HAS_RADIACODE:
                return False, f"The 'radiacode' library failed to load.\n\nInternal Error: {IMPORT_ERROR_MSG}\n\nMake sure you are launching the app from the '(gammaspec)' terminal!"

            time.sleep(0.2)  # Give WinUSB kernel sub-system 200ms to settle bus state
            
            try:
                self.device = RadiaCode()
                self.is_connected = True
                self.connection_type = "USB"
                if self._is_connected_device_zero():
                    self.disconnect()
                    return False, UNSUPPORTED_ZERO_MSG
                self._conn_token += 1
                self._prime_telemetry_cache()
                self._schedule_raredata_prime(self._conn_token)
                return True, "USB connection successful"
            except Exception as e:
                self.disconnect()
                if "No backend available" in str(e) or "find" in str(e).lower() or "NoneType" in str(e) or "access denied" in str(e).lower():
                    return False, f"USB Driver / Permission Error: {str(e)}\n\n1. Close any official Radiacode software in the Windows System Tray by the clock.\n2. Verify WinUSB driver in Zadig."
                return False, str(e)

    def connect_bluetooth(self, mac_address):
        """Attempts to connect via Bluetooth using the device MAC address."""
        with self._io_lock:
            self.disconnect()
            if not HAS_RADIACODE:
                return False, f"The 'radiacode' library failed to load.\n\nInternal Error: {IMPORT_ERROR_MSG}"

            time.sleep(0.2)

            try:
                self.device = RadiaCode(bluetooth_mac=mac_address)
                self.is_connected = True
                self.connection_type = "Bluetooth"
                if self._is_connected_device_zero():
                    self.disconnect()
                    return False, UNSUPPORTED_ZERO_MSG
                self._conn_token += 1
                self._prime_telemetry_cache()
                self._schedule_raredata_prime(self._conn_token)
                return True, "Bluetooth connection successful"
            except Exception as e:
                self.disconnect()
                return False, str(e)

    def disconnect(self):
        """Cleanly closes either a BLE GATT session or a USB connection."""
        with self._io_lock:
            self.is_connected = False
            self._conn_token += 1
            if self.device is not None:
                try:
                    self.device.close()
                except Exception:
                    pass
                self._release_usb_resources()
            
            self.device = None
            self.connection_type = None
            self._last_temp_poll = 0.0
            self._telemetry_fail_count = 0
            for k in self._telemetry_cache:
                self._telemetry_cache[k] = None
            
    def get_device_info(self):
        """Fetches the hardware serial number and firmware version."""
        with self._io_lock:
            if not self.is_connected or self.device is None:
                return ""
        
            try:
                fw = self.device.fw_version()
                hw = self.device.hw_serial_number()

                app_fw = fw[-1] if isinstance(fw, (list, tuple)) and fw and isinstance(fw[0], (list, tuple)) else fw
                if isinstance(app_fw, (list, tuple)) and len(app_fw) >= 2:
                    fw_str = f"{app_fw[0]}.{app_fw[1]}"
                else:
                    fw_str = str(app_fw)

                hw_str = hw[0] if isinstance(hw, (list, tuple)) else str(hw)

                return f"FW: {fw_str} | HW S/N: {hw_str}"
            except Exception as e:
                print(f"Device Info Error: {e}")
                return ""

    def read_calibration(self):
        """Reads the quadratic energy calibration constants from the detector."""
        with self._io_lock:
            if not self.is_connected or self.device is None: return None
        
            try:
                cal = self.device.energy_calib()
                if len(cal) >= 3:
                    return {'c': float(cal[0]), 'b': float(cal[1]), 'a': float(cal[2])}
                return None
            except Exception as e:
                print(f"Calibration Read Error: {e}")
                return None

    def write_calibration(self, a, b, c):
        """Writes the quadratic energy calibration constants to the detector."""
        with self._io_lock:
            if not self.is_connected or self.device is None: 
                return False, "Detector not connected."
        
            try:
                self.device.set_energy_calib([float(c), float(b), float(a)])
                return True, "Calibration successfully written to detector memory."
            except Exception as e:
                return False, f"Failed to write calibration: {str(e)}"

    def fetch_live_spectrum(self):
        """Fetches the accumulated spectrum currently active on the device."""
        with self._io_lock:
            if not self.is_connected or self.device is None:
                return None, 0.0
        
            try:
                raw_spec = self.device.spectrum()
                raw_spectrum = raw_spec.counts
                duration = raw_spec.duration.total_seconds() if hasattr(raw_spec, 'duration') else 0.0
            
                if not raw_spectrum: return None, 0.0
            
                df = pd.DataFrame({
                        'channel': range(len(raw_spectrum)),
                        'energy': [0.0] * len(raw_spectrum), 
                        'count': raw_spectrum
                        })
                return df, duration
            except Exception as e:
                print(f"Spectrum Fetch Error: {e}")
                # Breaks
                self.disconnect()
                return None, 0.0
        
    def _ingest_databuf_items(self, data):
        """Parses a DATA_BUF batch into (cps, dose) while always preserving RareData and uncertainties."""
        cps, dose = None, None
        if not data:
            return cps, dose

        for item in data:
            if hasattr(item, 'count_rate'):
                cps = float(item.count_rate)
            if hasattr(item, 'dose_rate'):
                dose = float(item.dose_rate) * 10000.0  # R/h -> uSv/h
            if hasattr(item, 'count_rate_err') and item.count_rate_err is not None:
                self._telemetry_cache['cps_err_pct'] = float(item.count_rate_err)
            if hasattr(item, 'dose_rate_err') and item.dose_rate_err is not None:
                self._telemetry_cache['dose_rate_err_pct'] = float(item.dose_rate_err)

            if type(item).__name__ == 'RareData':
                self._telemetry_cache['battery'] = float(item.charge_level)
                self._telemetry_cache['temperature'] = float(item.temperature)
                self._telemetry_cache['accumulated_dose'] = float(item.dose) * 10000.0  # R -> uSv
                self._telemetry_cache['dose_duration'] = int(item.duration)
                if hasattr(item, 'flags') and item.flags is not None:
                    self._telemetry_cache['rare_flags'] = int(item.flags)

        return cps, dose

    def _prime_telemetry_cache(self, max_chunks=5):
        """Drains queued DATA_BUF chunks on connect so the newest RareData and uncertainties are cached."""
        with self._io_lock:
            if not self.is_connected or self.device is None:
                return
            try:
                for _ in range(max_chunks):
                    data = self.device.data_buf()
                    if not data:
                        break
                    self._ingest_databuf_items(data)
            except Exception as e:
                print(f"Initial Telemetry Prime Notice: {e}")

    def read_temperature(self):
        """Reads the onboard AS6212-AWLT temperature sensor via VSFR.TEMP_degC."""
        with self._io_lock:
            if not self.is_connected or self.device is None or VSFR is None:
                return None
        
            try:
                temp = float(self.device._batch_read_vsfrs([VSFR.TEMP_degC])[0])
                self._telemetry_cache['temperature'] = temp
                self._last_temp_poll = time.monotonic()
                return temp
            except Exception as e:
                print(f"Temperature Read Error: {e}")
                return None

    def _schedule_raredata_prime(self, conn_token):
        """Non-blocking follow-up prime to catch connect-time RareData that arrives 1-3 s after handshake."""
        if self._telemetry_cache['battery'] is not None:
            return

        def _worker():
            for delay in (1.5, 2.0):
                time.sleep(delay)
                with self._io_lock:
                    if (
                        not self.is_connected
                        or self.device is None
                        or self._conn_token != conn_token
                        or self._telemetry_cache['battery'] is not None
                    ):
                        return
                self._prime_telemetry_cache(max_chunks=2)

        threading.Thread(target=_worker, daemon=True).start()

    def fetch_live_telemetry(self):
        """Fetches CPS, dose rate, relative uncertainties (%), periodic temperature (10 s), and cached RareData."""
        with self._io_lock:
            if not self.is_connected or self.device is None:
                return None

            try:
                data = self.device.data_buf()
                cps, dose = self._ingest_databuf_items(data)

                if self._last_temp_poll == 0.0 or (time.monotonic() - self._last_temp_poll) >= 10.0:
                    self.read_temperature()

                self._telemetry_fail_count = 0

                # Skip emitting a tick if data_buf() carried no rate packet, preventing false 0.0 drops
                if cps is None and dose is None:
                    return None

                return {
                        'cps': cps if cps is not None else 0.0,
                        'dose_rate': dose if dose is not None else 0.0,
                        'usb_power': self.connection_type == "USB",
                        **self._telemetry_cache,
                }
                
            except Exception as e:
                self._telemetry_fail_count += 1
                if "16 bytes required" not in str(e):
                    print(f"Telemetry Fetch Error ({self._telemetry_fail_count}/3): {e}")
                if self._telemetry_fail_count >= 3:
                    self.disconnect()
                return None
            
    def reset_spectrum(self):
        """Commands the physical detector to wipe its active spectrum memory."""
        with self._io_lock:
            if not self.is_connected or self.device is None:
                return False
            try:
                self.device.spectrum_reset()
                return True
            except Exception as e:
                print(f"Spectrum Reset Error: {e}")
                return False
            
    def drain_data_buf(self):
        """Flushes pre-reset rate packets from DATA_BUF while preserving any RareData and uncertainties."""
        with self._io_lock:
            if not self.is_connected or self.device is None:
                return
            try:
                for _ in range(3):
                    data = self.device.data_buf()
                    if not data:
                        break
                    self._ingest_databuf_items(data)
            except Exception:
                pass

    def read_hardware_metadata(self):
        """Thread-safe one-shot read of serial number, firmware version, and derived model name."""
        with self._io_lock:
            if not self.is_connected or self.device is None:
                return None
            dev = self.device
            serial_number = None
            firmware_version = None
            detector_model = "Radiacode 110"
            try:
                if hasattr(dev, 'hw_serial_number'):
                    hw = dev.hw_serial_number()
                    sn_str = str(hw[0] if isinstance(hw, (list, tuple)) else hw)
                    if sn_str and "object at" not in sn_str:
                        serial_number = sn_str

                if hasattr(dev, 'fw_version'):
                    fw = dev.fw_version()
                    app_fw = fw[-1] if isinstance(fw, tuple) and isinstance(fw[0], tuple) else fw
                    if isinstance(app_fw, (list, tuple)) and len(app_fw) >= 2:
                        firmware_version = f"{app_fw[0]}.{app_fw[1]}"
                    else:
                        firmware_version = str(app_fw)

                model_str = ""
                if hasattr(dev, 'serial_number'):
                    try:
                        prod_sn = dev.serial_number()
                        model_str = str(prod_sn[0] if isinstance(prod_sn, (list, tuple)) else prod_sn).upper()
                    except Exception:
                        model_str = ""

                if '103G' in model_str:
                    detector_model = "Radiacode 103G"
                elif '103' in model_str:
                    detector_model = "Radiacode 103"
                elif '102' in model_str:
                    detector_model = "Radiacode 102"
                elif '110' in model_str:
                    detector_model = "Radiacode 110"

                return {
                    'serial_number': serial_number,
                    'firmware_version': firmware_version,
                    'detector_model': detector_model,
                }
            except Exception:
                return None        
            
    def set_device_settings(self, sound_on=None, vibro_on=None):
        with self._io_lock:
            if not self.is_connected or self.device is None: 
                return
            try:
                if sound_on is not None: self.device.set_sound_ctrl(sound_on)
                if vibro_on is not None: self.device.set_vibro_ctrl(vibro_on)
            except Exception: pass
    
    def _is_connected_device_zero(self) -> bool:
        """Inspects device serial number, configuration, and USB strings for Radiacode Zero."""
        if self.device is None:
            return False

        candidates = []
        for attr in ("serial_number", "hw_serial_number", "configuration"):
            fn = getattr(self.device, attr, None)
            if callable(fn):
                try:
                    val = fn()
                    if val is not None:
                        candidates.append(str(val))
                except Exception:
                    pass

        try:
            import usb.util
            conn = getattr(self.device, '_connection', self.device)
            dev = getattr(conn, '_dev', getattr(self.device, '_dev', None))
            if dev is not None:
                for idx_attr in ("iProduct", "iSerialNumber"):
                    idx = getattr(dev, idx_attr, 0)
                    if idx:
                        candidates.append(usb.util.get_string(dev, idx))
        except Exception:
            pass

        return any(is_radiacode_zero(c) for c in candidates)