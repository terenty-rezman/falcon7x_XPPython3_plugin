import os
import math
import time
import platform
import subprocess
from XPPython3 import xp

try:
    import winsound
    HAS_WINSOUND = False
except ImportError:
    HAS_WINSOUND = False


class PythonInterface:
    def XPluginStart(self):
        self.Name = "Falcon 7X EGPWS Mountain Terrain Core"
        self.Sig = "sim.custom.egpws_core"
        self.Desc = "EGPWS FLTA Look-Ahead + Mode 2A/2B & Mode 4A (CODDE 1 ATA 34_5_10)"

        self.flta_enabled = True
        self.terrain_awareness_high_integrity = False

        # -------------------------------------------------------------
        # 1. ВХОДНЫЕ ДАТАРЕФЫ САМОЛЕТА И СИМУЛЯТОРА
        # -------------------------------------------------------------
        self.dr_on_ground = xp.findDataRef("sim/flightmodel/failures/onground_any")
        self.dr_y_agl_m = xp.findDataRef("sim/flightmodel/position/y_agl")
        self.dr_rad_alt = xp.findDataRef("sim/cockpit2/gauges/indicators/radio_altimeter_height_ft_pilot")
        self.dr_kias = xp.findDataRef("sim/flightmodel/position/indicated_airspeed")
        self.dr_gs = xp.findDataRef("sim/flightmodel/position/groundspeed")
        self.dr_gear = xp.findDataRef("sim/cockpit2/controls/gear_handle_down")
        self.dr_flaps = xp.findDataRef("sim/flightmodel/controls/flaprqst")
        self.dr_roll = xp.findDataRef("sim/flightmodel/position/phi")
        self.dr_psi = xp.findDataRef("sim/flightmodel/position/psi")

        self.dr_local_x = xp.findDataRef("sim/flightmodel/position/local_x")
        self.dr_local_y = xp.findDataRef("sim/flightmodel/position/local_y")
        self.dr_local_z = xp.findDataRef("sim/flightmodel/position/local_z")
        self.dr_local_vx = xp.findDataRef("sim/flightmodel/position/local_vx")
        self.dr_local_vy = xp.findDataRef("sim/flightmodel/position/local_vy")
        self.dr_local_vz = xp.findDataRef("sim/flightmodel/position/local_vz")

        self.dr_hdef = xp.findDataRef("sim/cockpit/radios/nav1_hdef_dot")
        self.dr_vdef = xp.findDataRef("sim/cockpit/radios/nav1_vdef_dot")
        self.dr_has_gs = xp.findDataRef("sim/cockpit/radios/nav1_has_glideslope")

        self.dr_gpws = xp.findDataRef("sim/cockpit2/annunciators/gpws")
        self.dr_gnd_prox = xp.findDataRef("sim/cockpit/warnings/annunciators/ground_proximity")
        self.dr_pull_up = xp.findDataRef("sim/cockpit2/annunciators/pull_up")

        # -------------------------------------------------------------
        # 2. ЗОНД РЕЛЬЕФА И ТАЙМЕР FLTA (~3.3 Гц)
        # -------------------------------------------------------------
        self.terrain_probe = xp.createProbe(xp.ProbeY)
        self.last_flta_scan = 0.0
        self.flta_scan_interval = 0.30
        self.cached_flta = (0, "", 0)
        self.lookahead_min_clearance_ft = 9999.0
        self.lookahead_tti_sec = 99.9
        self.lookahead_tcr_fpm = 0.0

        # -------------------------------------------------------------
        # 3. АУДИОФАЙЛЫ И КРОССПЛАТФОРМЕННЫЙ ПЛЕЕР
        # -------------------------------------------------------------
        snd_dir = os.path.join(xp.getSystemPath(), "Resources", "plugins", "PythonPlugins", "tcas_sounds")
        self.snd_too_low = os.path.join(snd_dir, "too_low_terrain.wav")
        self.snd_terrain = os.path.join(snd_dir, "terrain.wav")
        self.snd_pull_up = os.path.join(snd_dir, "pull_up.wav")

        self.last_played = 0.0
        self.repeat_interval = 1.8
        self.last_played_filename = ""
        self.audio_proc = None

        # -------------------------------------------------------------
        # 4. ВНУТРЕННЕЕ СОСТОЯНИЕ, СТАБИЛИЗАТОР И LATCH
        # -------------------------------------------------------------
        self.audio_alert_id = 0
        self.alert_level_id = 0
        self.active_mode_id = 0
        self.active_mode_str = "NONE"
        self.active_aural = ""
        self.tcr_fpm = 0.0

        self.stable_mode_id = 0
        self.stable_mode_str = "NONE"
        self.mode_hold_until = 0.0

        self.alert_latched_until = 0.0
        self.latched_level = 0
        self.latched_mode = 0
        self.latched_mode_str = "NONE"
        self.latched_aural = ""
        self.latched_audio_id = 0

        self.log_msg_bytes = b"INIT: EGPWS FLTA + MODE 2A/2B/4A ARMED"
        self.log_count = 0
        self.prev_alert_level = "NONE"
        self.prev_active_mode = "NONE"
        self._hud_err_logged = False

        self.alt_buffer = []
        self.liftoff_time = 0.0
        self.was_on_ground = True

        # -------------------------------------------------------------
        # 5. РЕГИСТРАЦИЯ КАСТОМНЫХ DATAREFS
        # -------------------------------------------------------------
        self.accessors = []
        try:
            self.accessors.append(xp.registerDataAccessor(
                "sim/custom/egpws/log_msg", dataType=xp.Type_Data, writable=0,
                readData=self._cb_read_log_msg
            ))
            self.accessors.append(xp.registerDataAccessor(
                "sim/custom/egpws/log_count", dataType=xp.Type_Int, writable=0,
                readInt=lambda rc: int(self.log_count)
            ))
            self.accessors.append(xp.registerDataAccessor(
                "sim/custom/egpws/tcr_fpm", dataType=xp.Type_Float, writable=0,
                readFloat=lambda rc: float(self.tcr_fpm)
            ))
            self.accessors.append(xp.registerDataAccessor(
                "sim/custom/egpws/audio_alert", dataType=xp.Type_Int, writable=0,
                readInt=lambda rc: int(self.audio_alert_id)
            ))
            self.accessors.append(xp.registerDataAccessor(
                "sim/custom/egpws/alert_level", dataType=xp.Type_Int, writable=0,
                readInt=lambda rc: int(self.alert_level_id)
            ))
            self.accessors.append(xp.registerDataAccessor(
                "sim/custom/egpws/active_mode", dataType=xp.Type_Int, writable=0,
                readInt=lambda rc: int(self.active_mode_id)
            ))
            self.accessors.append(xp.registerDataAccessor(
                "sim/custom/egpws/flta_clearance_ft", dataType=xp.Type_Float, writable=0,
                readFloat=lambda rc: float(self.lookahead_min_clearance_ft)
            ))
        except Exception as e:
            xp.log(f"[EGPWS] DataRef register error: {e}\n")

        self.loop_id = xp.createFlightLoop(self._check_egpws)
        xp.scheduleFlightLoop(self.loop_id, 0.1, 1)
        xp.registerDrawCallback(self._draw_hud_bottom_right, xp.Phase_Window, 0, None)

        return self.Name, self.Sig, self.Desc

    @staticmethod
    def _interp(x, points):
        """Кусочно-линейная интерполяция по списку точек [(x0, y0), (x1, y1), ...]"""
        if x <= points[0][0]:
            return points[0][1]
        if x >= points[-1][0]:
            return points[-1][1]
        for i in range(len(points) - 1):
            x0, y0 = points[i]
            x1, y1 = points[i + 1]
            if x0 <= x <= x1:
                if x1 == x0:
                    return y0
                return y0 + ((x - x0) / (x1 - x0)) * (y1 - y0)
        return points[-1][1]

    def _reset_state(self, reason="RESET"):
        """Полный сброс буферов, таймеров, звука и удержаний при смене ВС или позиции"""
        self.alt_buffer.clear()
        self.liftoff_time = 0.0
        self.was_on_ground = True

        self.tcr_fpm = 0.0
        self.last_flta_scan = 0.0
        self.cached_flta = (0, "", 0)
        self.lookahead_min_clearance_ft = 9999.0
        self.lookahead_tti_sec = 99.9
        self.lookahead_tcr_fpm = 0.0

        self.alert_latched_until = 0.0
        self.latched_level = 0
        self.latched_mode = 0
        self.latched_mode_str = "NONE"
        self.latched_aural = ""
        self.latched_audio_id = 0

        self.stable_mode_id = 0
        self.stable_mode_str = "NONE"
        self.mode_hold_until = 0.0

        self.audio_alert_id = 0
        self.alert_level_id = 0
        self.active_mode_id = 0
        self.active_mode_str = "NONE"
        self.active_aural = ""
        self.prev_alert_level = "NONE"
        self.prev_active_mode = "NONE"

        self.last_played = 0.0
        self.last_played_filename = ""
        self._stop_sound()
        self._update_annunciators(False, False)
        self._write_dref_log(f"STATE {reason}")

    def XPluginStop(self):
        self._stop_sound()
        if self.loop_id:
            xp.destroyFlightLoop(self.loop_id)
        if self.terrain_probe:
            xp.destroyProbe(self.terrain_probe)
            self.terrain_probe = None
        for acc in self.accessors:
            try:
                xp.unregisterDataAccessor(acc)
            except Exception:
                pass
        self.accessors.clear()
        try:
            xp.unregisterDrawCallback(self._draw_hud_bottom_right, xp.Phase_Window, 0, None)
        except Exception:
            pass

    def XPluginEnable(self):
        return 1

    def XPluginDisable(self):
        self._stop_sound()

    def XPluginReceiveMessage(self, inFromWho, inMessage, inParam):
        if inMessage in (xp.MSG_PLANE_LOADED, xp.MSG_AIRPORT_LOADED, xp.MSG_PLANE_CRASHED):
            if inParam == 0 or inMessage == xp.MSG_AIRPORT_LOADED:
                self._reset_state("AIRCRAFT/POS CHANGED")

    def _stop_sound(self):
        """Принудительная остановка текущего звука перед запуском нового"""
        if HAS_WINSOUND:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass
        if self.audio_proc and self.audio_proc.poll() is None:
            try:
                self.audio_proc.terminate()
            except Exception:
                pass
            self.audio_proc = None

    def _play_sound(self, preferred_file):
        target = preferred_file if (preferred_file and os.path.exists(preferred_file)) else self.snd_too_low
        if not os.path.exists(target):
            self.last_played_filename = ""
            return

        self._stop_sound()
        self.last_played_filename = os.path.basename(target)

        if HAS_WINSOUND:
            try:
                winsound.PlaySound(
                    target,
                    winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
                )
                return
            except Exception as e:
                xp.log(f"[EGPWS Audio ERROR] {e}\n")

        sys_name = platform.system()
        try:
            if sys_name == "Darwin":
                self.audio_proc = subprocess.Popen(["afplay", target])
            elif sys_name == "Linux":
                self.audio_proc = subprocess.Popen(["aplay", "-q", target])
        except Exception as e:
            xp.log(f"[EGPWS Fallback Audio ERROR] {e}\n")

    def _cb_read_log_msg(self, refcon, values, offset, count):
        msg = self.log_msg_bytes
        if values is None:
            return len(msg)
        chunk = msg[offset:offset + count]
        values.extend(chunk)
        return len(chunk)

    def _write_dref_log(self, text):
        self.log_msg_bytes = text[:120].encode("utf-8") + b"\x00"
        self.log_count = (self.log_count + 1) % 999999
        xp.log(f"[EGPWS_DRT_LOG] {text}\n")

    def _scan_terrain_ahead(self, agl_ft, is_approach_cfg):
        """
        Оптимизированный FLTA-локатор (15 проб/тик): 5 временных срезов x 3 луча.
        Зонд пускается с высоты ac_y + 10000.0 м, чтобы гарантированно захватывать вершины выше самолета.
        """
        if not self.flta_enabled or not self.terrain_probe:
            return 0, "", 0

        gs_ms = xp.getDataf(self.dr_gs) if self.dr_gs else 0.0
        if gs_ms < 30.0:
            self.lookahead_min_clearance_ft = 9999.0
            self.lookahead_tti_sec = 99.9
            self.lookahead_tcr_fpm = 0.0
            return 0, "", 0

        ac_x = xp.getDataf(self.dr_local_x)
        ac_y = xp.getDataf(self.dr_local_y)
        ac_z = xp.getDataf(self.dr_local_z)
        vx = xp.getDataf(self.dr_local_vx)
        vy = xp.getDataf(self.dr_local_vy)
        vz = xp.getDataf(self.dr_local_vz)

        horiz_spd = math.hypot(vx, vz)
        if horiz_spd > 15.0:
            dir_x = vx / horiz_spd
            dir_z = vz / horiz_spd
        else:
            psi_rad = math.radians(xp.getDataf(self.dr_psi))
            dir_x = math.sin(psi_rad)
            dir_z = -math.cos(psi_rad)

        time_steps = [3.0, 6.0, 9.5, 12.5, 15.0]
        fan_angles = [0.0, math.radians(-3.5), math.radians(3.5)]

        rtc_caution_ft = 250.0 if is_approach_cfg else 500.0
        rtc_warning_ft = 120.0 if is_approach_cfg else 245.0

        min_clearance_ft = 9999.0
        crit_tti = 99.9
        max_ahead_tcr = 0.0
        flta_level = 0

        # Стартуем луч на 10 000 м выше борта, чтобы пробивать любую гору сверху вниз
        probe_start_y = ac_y + 10000.0

        for t_sec in time_steps:
            dist_m = gs_ms * t_sec
            eff_vy = max(vy, -15.0)
            pred_ac_y = ac_y + (eff_vy * t_sec)

            for ang in fan_angles:
                cos_a = math.cos(ang)
                sin_a = math.sin(ang)
                ray_dx = dir_x * cos_a - dir_z * sin_a
                ray_dz = dir_x * sin_a + dir_z * cos_a

                probe_x = ac_x + ray_dx * dist_m
                probe_z = ac_z + ray_dz * dist_m

                info = xp.probeTerrainXYZ(self.terrain_probe, probe_x, probe_start_y, probe_z)
                if info.result == xp.ProbeHitTerrain:
                    clearance_ft = (pred_ac_y - info.locationY) * 3.28084

                    if clearance_ft < min_clearance_ft:
                        min_clearance_ft = clearance_ft
                        crit_tti = t_sec

                    terrain_rise_ft = (info.locationY - (ac_y - (agl_ft / 3.28084))) * 3.28084
                    if terrain_rise_ft > 0.0:
                        ahead_tcr = (terrain_rise_ft / t_sec) * 60.0
                        if ahead_tcr > max_ahead_tcr:
                            max_ahead_tcr = ahead_tcr

                    if t_sec <= 10.0 and clearance_ft < rtc_warning_ft:
                        flta_level = max(flta_level, 2)
                    elif t_sec <= 15.0 and clearance_ft < rtc_caution_ft:
                        flta_level = max(flta_level, 1)

        self.lookahead_min_clearance_ft = min_clearance_ft
        self.lookahead_tti_sec = crit_tti
        self.lookahead_tcr_fpm = max_ahead_tcr

        if flta_level == 2:
            return 2, "PULL UP", 2
        elif flta_level == 1:
            return 1, "TERRAIN TERRAIN", 1
        return 0, "", 0

    def _check_egpws(self, sinceLast, sinceLastLoop, counter, refcon):
        now_sim = xp.getElapsedTime()
        now_wall = time.time()

        on_ground = xp.getDatai(self.dr_on_ground) == 1 if self.dr_on_ground else False

        if self.dr_y_agl_m:
            agl_ft = xp.getDataf(self.dr_y_agl_m) * 3.28084
        elif self.dr_rad_alt:
            agl_ft = xp.getDataf(self.dr_rad_alt)
        else:
            agl_ft = 0.0

        kias = xp.getDataf(self.dr_kias) if self.dr_kias else 0.0
        gear_down = xp.getDatai(self.dr_gear) == 1 if self.dr_gear else False
        flaps_ratio = xp.getDataf(self.dr_flaps) if self.dr_flaps else 0.0
        own_vy_fpm = (xp.getDataf(self.dr_local_vy) * 196.8504) if self.dr_local_vy else 0.0
        roll_deg = abs(xp.getDataf(self.dr_roll)) if self.dr_roll else 0.0

        if self.was_on_ground and not on_ground:
            self.liftoff_time = now_sim
            self._write_dref_log(f"LIFTOFF at {now_sim:.1f}s | Mode 2B window 60s")
        elif not self.was_on_ground and on_ground:
            self._write_dref_log("TOUCHDOWN: system inhibited")
        self.was_on_ground = on_ground

        if on_ground:
            self.alt_buffer.clear()
            self.tcr_fpm = 0.0
            self.lookahead_min_clearance_ft = 9999.0
            self.lookahead_tcr_fpm = 0.0
            self.audio_alert_id = 0
            self.alert_level_id = 0
            self.active_mode_id = 0
            self.active_mode_str = "ON GROUND"
            self.active_aural = ""
            self.alert_latched_until = 0.0
            self.latched_level = 0
            self.stable_mode_id = 0
            self.stable_mode_str = "NONE"
            self._update_annunciators(False, False)
            return 0.1

        # -------------------------------------------------------------
        # 1. РАСЧЕТ ТЕКУЩЕГО TCR + FLTA НА ПОНИЖЕННОЙ ЧАСТОТЕ (~3.3 Гц)
        # -------------------------------------------------------------
        self.alt_buffer.append((now_sim, agl_ft))
        while len(self.alt_buffer) > 2 and (now_sim - self.alt_buffer[0][0]) > 0.25:
            self.alt_buffer.pop(0)

        inst_nadir_tcr = 0.0
        if len(self.alt_buffer) >= 2:
            t_old, alt_old = self.alt_buffer[0]
            dt_buf = now_sim - t_old
            if dt_buf >= 0.09:
                inst_nadir_tcr = max(0.0, -((agl_ft - alt_old) / dt_buf) * 60.0)

        is_landing_flaps = (flaps_ratio >= 0.85)
        is_post_takeoff = (now_sim - self.liftoff_time) <= 60.0
        has_gs = xp.getDatai(self.dr_has_gs) == 1 if self.dr_has_gs else False
        h_def = abs(xp.getDataf(self.dr_hdef)) if self.dr_hdef else 99.0
        v_def = abs(xp.getDataf(self.dr_vdef)) if self.dr_vdef else 99.0
        is_ils_centered = has_gs and (h_def <= 0.8) and (v_def <= 0.8)
        is_approach_cfg = is_landing_flaps or is_post_takeoff or is_ils_centered

        if (now_sim - self.last_flta_scan) >= self.flta_scan_interval or self.last_flta_scan == 0.0:
            self.cached_flta = self._scan_terrain_ahead(agl_ft, is_approach_cfg)
            self.last_flta_scan = now_sim

        flta_lvl, flta_aural, flta_aud_id = self.cached_flta

        self.tcr_fpm = (0.30 * self.tcr_fpm) + (0.70 * inst_nadir_tcr)
        if self.tcr_fpm < 15.0:
            self.tcr_fpm = 0.0

        raw_mode_id = 0
        raw_level_id = 0
        raw_audio_id = 0
        raw_mode_str = "NONE"
        raw_aural_txt = ""

        rad_alt_valid = (roll_deg <= 40.0)

        # -------------------------------------------------------------
        # 2. ПРИОРИТЕТ 1: FLTA (УПРЕЖДАЮЩЕЕ СТОЛКНОВЕНИЕ С РЕЛЬЕФОМ)
        # -------------------------------------------------------------
        if flta_lvl > 0 and agl_ft <= 3500.0:
            raw_mode_id = 70
            raw_mode_str = "FLTA"
            raw_level_id = flta_lvl
            raw_audio_id = flta_aud_id
            raw_aural_txt = flta_aural

        # -------------------------------------------------------------
        # 3. ПРИОРИТЕТ 2: MODE 2A / 2B (EXCESSIVE TERRAIN CLOSURE RATE)
        # -------------------------------------------------------------
        if raw_level_id == 0 and rad_alt_valid and (30.0 <= agl_ft <= 2450.0):
            if is_approach_cfg:
                if 200.0 <= agl_ft <= 860.0:
                    tcr_caut = 2600.0 + ((agl_ft - 200.0) / 660.0) * 500.0
                    max_alt = 860.0 - ((self.tcr_fpm - 3100.0) / 6900.0) * 560.0 if self.tcr_fpm > 3100.0 else 860.0

                    if agl_ft <= max_alt and self.tcr_fpm >= tcr_caut:
                        raw_mode_id = 22
                        raw_mode_str = "2B"
                        tcr_warn = tcr_caut + 350.0
                        if self.tcr_fpm >= tcr_warn:
                            raw_level_id = 2
                            if gear_down and is_landing_flaps:
                                raw_audio_id = 6
                                raw_aural_txt = "TERRAIN"
                            else:
                                raw_audio_id = 2
                                raw_aural_txt = "PULL UP"
                        else:
                            raw_level_id = 1
                            raw_audio_id = 1
                            raw_aural_txt = "TERRAIN TERRAIN"
            else:
                if self.terrain_awareness_high_integrity:
                    max_alt_caution = 950.0
                    max_alt_warning = 950.0
                else:
                    spd_ratio = max(0.0, min(1.0, (kias - 220.0) / 90.0))
                    max_alt_caution = 1650.0 + (300.0 * spd_ratio)
                    max_alt_warning = 1400.0 + (250.0 * spd_ratio)

                dive_bias = max(0.0, -own_vy_fpm * 0.25)
                eff_tcr = self.tcr_fpm + dive_bias

                caut_curve_2a = [
                    (30.0, 1200.0),
                    (500.0, 1500.0),
                    (1000.0, 2200.0),
                    (1250.0, 2800.0),
                    (1650.0, 4000.0),
                    (1950.0, 6000.0)
                ]
                warn_curve_2a = [
                    (30.0, 1500.0),
                    (500.0, 2000.0),
                    (1000.0, 2700.0),
                    (1250.0, 3300.0),
                    (1400.0, 4500.0),
                    (1650.0, 6500.0)
                ]

                tcr_caut_thresh = self._interp(agl_ft, caut_curve_2a)
                tcr_warn_thresh = self._interp(agl_ft, warn_curve_2a)

                if agl_ft <= max_alt_caution and eff_tcr >= tcr_caut_thresh:
                    raw_mode_id = 21
                    raw_mode_str = "2A"
                    if agl_ft <= max_alt_warning and eff_tcr >= tcr_warn_thresh:
                        raw_level_id = 2
                        raw_audio_id = 2
                        raw_aural_txt = "PULL UP"
                    else:
                        raw_level_id = 1
                        raw_audio_id = 1
                        raw_aural_txt = "TERRAIN TERRAIN"

        # -------------------------------------------------------------
        # 4. ПРИОРИТЕТ 3: MODE 4A (ОПАСНАЯ КОНФИГУРАЦИЯ - ШАССИ УБРАНЫ)
        # -------------------------------------------------------------
        if raw_level_id == 0 and rad_alt_valid and (10.0 <= agl_ft <= 1000.0):
            if not gear_down:
                if kias < 190.0:
                    if agl_ft <= 500.0:
                        raw_mode_id = 41
                        raw_mode_str = "4A"
                        raw_level_id = 2
                        raw_audio_id = 4
                        raw_aural_txt = "TOO LOW GEAR"
                else:
                    spd_ratio_4a = max(0.0, min(1.0, (kias - 190.0) / 60.0))
                    limit_4a = 500.0 + (500.0 * spd_ratio_4a)
                    if agl_ft <= limit_4a:
                        raw_mode_id = 41
                        raw_mode_str = "4A"
                        raw_level_id = 2
                        raw_audio_id = 3
                        raw_aural_txt = "TOO LOW TERRAIN"

        # Фоновый режим мониторинга для отображения на HUD, если нет активной тревоги
        if raw_mode_id == 0:
            if is_approach_cfg:
                raw_mode_id = 22
                raw_mode_str = "2B"
            else:
                raw_mode_id = 21
                raw_mode_str = "2A"

        # -------------------------------------------------------------
        # 5. СТАБИЛИЗАЦИЯ РЕЖИМА И LATCH
        # -------------------------------------------------------------
        if raw_mode_id != self.stable_mode_id:
            if raw_level_id > self.alert_level_id or now_sim >= self.mode_hold_until:
                self.stable_mode_id = raw_mode_id
                self.stable_mode_str = raw_mode_str
                self.mode_hold_until = now_sim + 2.0

        eff_mode_id = self.stable_mode_id
        eff_mode_str = self.stable_mode_str

        if raw_level_id > 0:
            self.alert_latched_until = now_sim + 2.5
            self.latched_level = raw_level_id
            self.latched_mode = eff_mode_id
            self.latched_mode_str = eff_mode_str
            self.latched_aural = raw_aural_txt
            self.latched_audio_id = raw_audio_id
        else:
            if own_vy_fpm >= 1000.0 and self.tcr_fpm == 0.0 and flta_lvl == 0:
                self.alert_latched_until = min(self.alert_latched_until, now_sim + 0.4)

        if now_sim < self.alert_latched_until:
            active_lvl = max(raw_level_id, self.latched_level)
            active_m_id = eff_mode_id if raw_level_id > 0 else self.latched_mode
            active_m_str = eff_mode_str if raw_level_id > 0 else self.latched_mode_str
            active_a_txt = raw_aural_txt if raw_level_id > 0 else self.latched_aural
            active_aud_id = raw_audio_id if raw_level_id > 0 else self.latched_audio_id
        else:
            active_lvl = 0
            active_m_id = eff_mode_id
            active_m_str = eff_mode_str
            active_a_txt = ""
            active_aud_id = 0

        sound_to_play = None
        if active_lvl != 0:
            if active_a_txt == "PULL UP":
                sound_to_play = self.snd_pull_up
            elif "TERRAIN" in active_a_txt and active_a_txt != "TOO LOW TERRAIN":
                sound_to_play = self.snd_terrain
            else:
                sound_to_play = self.snd_too_low

        # -------------------------------------------------------------
        # 6. ЛОГИРОВАНИЕ И ВЫВОД
        # -------------------------------------------------------------
        lvl_str = "NONE" if active_lvl == 0 else ("CAUTION" if active_lvl == 1 else "WARNING")
        if lvl_str != self.prev_alert_level or (active_lvl > 0 and active_m_str != self.prev_active_mode):
            if active_lvl != 0:
                msg = (f"TRIG M{active_m_str} [{lvl_str}] '{active_a_txt}' | "
                       f"H={agl_ft:.0f} CLR={self.lookahead_min_clearance_ft:.0f}ft({self.lookahead_tti_sec:.1f}s)")
                self._write_dref_log(msg)
            elif self.prev_alert_level != "NONE" and active_lvl == 0:
                msg = f"CLEAR M{self.prev_active_mode} -> NORMAL | H={agl_ft:.0f}"
                self._write_dref_log(msg)

            self.prev_alert_level = lvl_str
            self.prev_active_mode = active_m_str

        escalated_to_warn = (active_lvl == 2 and self.alert_level_id < 2)

        self.audio_alert_id = active_aud_id
        self.alert_level_id = active_lvl
        self.active_mode_id = active_m_id
        self.active_mode_str = active_m_str
        self.active_aural = active_a_txt

        self._update_annunciators(active_lvl == 2, active_lvl == 1)

        if active_lvl != 0:
            interval = 1.3 if active_a_txt == "PULL UP" else self.repeat_interval
            if escalated_to_warn or (now_wall - self.last_played >= interval):
                self._play_sound(sound_to_play)
                self.last_played = now_wall

        return 0.1

    def _update_annunciators(self, is_warn, is_caut):
        if self.dr_pull_up:
            xp.setDatai(self.dr_pull_up, 1 if is_warn else 0)
        if self.dr_gnd_prox:
            xp.setDatai(self.dr_gnd_prox, 1 if (is_warn or is_caut) else 0)
        if self.dr_gpws:
            xp.setDatai(self.dr_gpws, 1 if (is_warn or is_caut) else 0)

    def _draw_hud_bottom_right(self, phase, is_before, refcon):
        try:
            w, h = xp.getScreenSize()
            screen_w = w if w > 0 else 1920
            box_x = screen_w - 440
            base_y = 145

            on_ground = xp.getDatai(self.dr_on_ground) == 1 if self.dr_on_ground else False
            if self.dr_y_agl_m:
                agl_ft = xp.getDataf(self.dr_y_agl_m) * 3.28084
            elif self.dr_rad_alt:
                agl_ft = xp.getDataf(self.dr_rad_alt)
            else:
                agl_ft = 0.0

            log_display = self.log_msg_bytes.decode("utf-8", errors="ignore").rstrip("\x00")

            mode_label = (
                f"MODE {self.active_mode_str}"
                if not str(self.active_mode_str).startswith("MODE") and self.active_mode_str != "FLTA"
                else self.active_mode_str
            )

            if on_ground:
                col_head = [0.6, 0.6, 0.6]
                status_txt = "ON GROUND (INHIBITED)"
            elif self.alert_level_id == 2:
                col_head = [1.0, 0.1, 0.1]
                status_txt = f"{mode_label} [WARNING - {self.active_aural}]"
            elif self.alert_level_id == 1:
                col_head = [1.0, 0.8, 0.0]
                status_txt = f"{mode_label} [CAUTION - {self.active_aural}]"
            else:
                col_head = [0.2, 0.9, 1.0]
                status_txt = f"ARMED (MONITORING {mode_label})"

            xp.drawString(col_head, box_x, base_y, f"EGPWS: {status_txt}", None, xp.Font_Basic)
            xp.drawString([1.0, 1.0, 0.3], box_x, base_y - 18,
                          f"DRT LOG #{self.log_count}: {log_display}", None, xp.Font_Basic)

            tcr_col = [1.0, 0.3, 0.3] if self.tcr_fpm > 2000.0 else [0.8, 0.8, 0.8]
            clr_str = f"{self.lookahead_min_clearance_ft:.0f}ft@{self.lookahead_tti_sec:.1f}s" if self.lookahead_min_clearance_ft < 9000 else "CLEAR"
            xp.drawString(tcr_col, box_x, base_y - 36,
                          f"TCR: {self.tcr_fpm:+.0f} fpm | AGL: {agl_ft:.0f} ft | FLTA: {clr_str}", None, xp.Font_Basic)

            now_wall = time.time()
            if self.alert_level_id != 0 and (now_wall - self.last_played < 1.3):
                snd_name = self.last_played_filename if self.last_played_filename else "AUDIO TRIGGER"
                xp.drawString([1.0, 0.2, 0.2], box_x, base_y - 54,
                              f"PLAYING: >>> {snd_name} <<<", None, xp.Font_Basic)
            else:
                xp.drawString([0.7, 0.7, 0.7], box_x, base_y - 54,
                              f"Audio ID: {self.audio_alert_id} | Level: {self.alert_level_id} | Mode: {self.active_mode_id}",
                              None, xp.Font_Basic)

        except Exception as e:
            if not self._hud_err_logged:
                xp.log(f"[EGPWS HUD ERROR] {e}\n")
                self._hud_err_logged = True
        return 1