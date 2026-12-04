# -*- coding: utf-8 -*-
import math
import sys
import time
from pathlib import Path
import requests
from PySide6.QtCore import QObject, QThread, QUrl, Property, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

API_BASE_URL = "http://127.0.0.1:8201"
POLL_INTERVAL_SEC = 0.25
DEFAULT_RANGE_NM = 22.0
EARTH_RADIUS_NM = 3440.065


def haversine_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(dlambda / 2.0) ** 2)
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_NM * c


def initial_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dlambda = math.radians(lon2 - lon1)
    y = math.sin(dlambda) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlambda)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def angle_diff_deg(a: float, b: float) -> float:
    diff = (a - b + 180.0) % 360.0 - 180.0
    return abs(diff)


class VsdNetworkWorker(QThread):
    dataFetched = Signal(dict, dict, dict, bool)

    def __init__(self, base_url: str, parent=None):
        super().__init__(parent)
        self.base_url = base_url
        self.range_nm = DEFAULT_RANGE_NM
        self._running = True

    def stop(self):
        self._running = False
        self.wait(1500)

    def run(self):
        session = requests.Session()
        while self._running:
            start_ts = time.monotonic()
            rng = self.range_nm
            try:
                fms_resp = session.get(f"{self.base_url}/fms", timeout=1.0)
                route_resp = session.get(
                    f"{self.base_url}/terrain/route",
                    params={"range_nm": rng},
                    timeout=1.0
                )
                hdg_resp = session.get(
                    f"{self.base_url}/terrain/heading",
                    params={"distance_nm": rng},
                    timeout=1.0
                )
                if fms_resp.status_code == 200 and route_resp.status_code == 200 and hdg_resp.status_code == 200:
                    self.dataFetched.emit(
                        route_resp.json(),
                        hdg_resp.json(),
                        fms_resp.json(),
                        True
                    )
                else:
                    self.dataFetched.emit({}, {}, {}, False)
            except requests.RequestException:
                self.dataFetched.emit({}, {}, {}, False)

            elapsed = time.monotonic() - start_ts
            sleep_time = max(0.05, POLL_INTERVAL_SEC - elapsed)
            self.msleep(int(sleep_time * 1000))


class VsdController(QObject):
    dataChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._connected = False
        self._range_nm = DEFAULT_RANGE_NM
        self._selected_mode = "AUTO"
        self._effective_mode = "ATRK"

        self._terrain_points = []
        self._fms_profile = []
        self._current_alt_ft = 5500.0
        self._selected_alt_ft = 5500.0
        self._vertical_speed_fpm = 0.0
        self._ground_speed_kts = 240.0
        self._path_mode_active = False
        self._show_airplane = True
        self._blank_display = False

        self._worker = VsdNetworkWorker(API_BASE_URL, self)
        self._worker.dataFetched.connect(self._on_data_fetched)
        self._worker.start()

    def shutdown(self):
        self._worker.stop()

    @Slot(str)
    def setSelectedMode(self, mode: str):
        if mode in ("AUTO", "TRK", "FPL") and self._selected_mode != mode:
            self._selected_mode = mode
            self.dataChanged.emit()

    @Slot(int)
    def stepRange(self, delta: int):
        scales = [10.0, 22.0, 40.0, 80.0, 160.0]
        idx = min(range(len(scales)), key=lambda i: abs(scales[i] - self._range_nm))
        new_idx = max(0, min(len(scales) - 1, idx + (-1 if delta > 0 else 1)))
        self._range_nm = scales[new_idx]
        self._worker.range_nm = self._range_nm
        self.dataChanged.emit()

    @Slot(dict, dict, dict, bool)
    def _on_data_fetched(self, route_terrain: dict, hdg_terrain: dict, fms_data: dict, ok: bool):
        if not ok:
            if self._connected:
                self._connected = False
                self.dataChanged.emit()
            return

        self._connected = True
        ac = route_terrain.get("aircraft") or hdg_terrain.get("aircraft") or {}
        if ac:
            self._current_alt_ft = float(ac.get("altitude_ft", self._current_alt_ft))
            self._selected_alt_ft = float(ac.get("selected_alt_ft", self._current_alt_ft))
            self._vertical_speed_fpm = float(ac.get("vs_fpm", 0.0))
            self._ground_speed_kts = float(ac.get("gs_kts", 0.0))
            self._path_mode_active = bool(ac.get("vnav_path_active", False))

        waypoints = fms_data.get("waypoints", [])
        dest_idx = int(fms_data.get("destination_index", 0))
        valid_wps = [
            wp for wp in waypoints[dest_idx if 0 <= dest_idx < len(waypoints) else 0:]
            if abs(wp.get("latitude", 0.0)) > 0.001 or abs(wp.get("longitude", 0.0)) > 0.001
        ]
        has_active_fpl = len(valid_wps) > 0

        in_fpl_corridor = False
        if has_active_fpl and ac:
            ac_lat = float(ac.get("lat", 0.0))
            ac_lon = float(ac.get("lon", 0.0))
            ac_trk = float(ac.get("track_deg", 0.0))
            wp0 = valid_wps[0]
            brg_to_wp = initial_bearing_deg(ac_lat, ac_lon, wp0["latitude"], wp0["longitude"])
            dist_to_wp = haversine_nm(ac_lat, ac_lon, wp0["latitude"], wp0["longitude"])
            if angle_diff_deg(ac_trk, brg_to_wp) <= 18.0 or dist_to_wp <= 2.0:
                in_fpl_corridor = True

        if self._selected_mode == "TRK":
            self._effective_mode = "TRK"
            chosen_terrain = hdg_terrain
            self._show_airplane = True
            self._blank_display = False
        elif self._selected_mode == "FPL":
            self._effective_mode = "FPL"
            chosen_terrain = route_terrain
            self._show_airplane = False
            self._blank_display = not has_active_fpl
        else:
            if has_active_fpl and in_fpl_corridor:
                self._effective_mode = "AFPL"
                chosen_terrain = route_terrain
            else:
                self._effective_mode = "ATRK"
                chosen_terrain = hdg_terrain
            self._show_airplane = True
            self._blank_display = False

        raw_points = chosen_terrain.get("points", [])
        self._terrain_points = [
            {
                "index": pt.get("index", 0),
                "dist_nm": float(pt.get("dist_nm", 0.0)),
                "elevation_ft": float(pt["elevation_ft"]) if pt.get("elevation_ft") is not None else 0.0,
                "valid": pt.get("elevation_ft") is not None,
            }
            for pt in raw_points
        ]

        fms_profile = []
        if has_active_fpl and self._effective_mode in ("AFPL", "FPL"):
            ac_lat = ac.get("lat") if ac else (raw_points[0].get("lat") if raw_points else None)
            ac_lon = ac.get("lon") if ac else (raw_points[0].get("lon") if raw_points else None)
            cum_dist_nm = 0.0
            prev_lat, prev_lon = ac_lat, ac_lon

            for wp in valid_wps:
                w_lat = wp.get("latitude", 0.0)
                w_lon = wp.get("longitude", 0.0)
                w_alt = float(wp.get("altitude_ft", 0.0))
                if prev_lat is not None and prev_lon is not None:
                    cum_dist_nm += haversine_nm(prev_lat, prev_lon, w_lat, w_lon)
                prev_lat, prev_lon = w_lat, w_lon

                fms_profile.append({
                    "id": wp.get("id", ""),
                    "dist_nm": round(cum_dist_nm, 2),
                    "altitude_ft": w_alt,
                })
                if cum_dist_nm > self._range_nm:
                    break

        self._fms_profile = fms_profile
        self.dataChanged.emit()

    @Property(bool, notify=dataChanged)
    def connected(self) -> bool:
        return self._connected

    @Property(str, notify=dataChanged)
    def selectedMode(self) -> str:
        return self._selected_mode

    @Property(str, notify=dataChanged)
    def effectiveMode(self) -> str:
        return self._effective_mode

    @Property(bool, notify=dataChanged)
    def showAirplane(self) -> bool:
        return self._show_airplane

    @Property(bool, notify=dataChanged)
    def blankDisplay(self) -> bool:
        return self._blank_display

    @Property(float, notify=dataChanged)
    def rangeNm(self) -> float:
        return self._range_nm

    @Property("QVariantList", notify=dataChanged)
    def terrainPoints(self) -> list:
        return self._terrain_points

    @Property("QVariantList", notify=dataChanged)
    def fmsProfile(self) -> list:
        return self._fms_profile

    @Property(float, notify=dataChanged)
    def currentAltFt(self) -> float:
        return self._current_alt_ft

    @Property(float, notify=dataChanged)
    def selectedAltFt(self) -> float:
        return self._selected_alt_ft

    @Property(float, notify=dataChanged)
    def verticalSpeedFpm(self) -> float:
        return self._vertical_speed_fpm

    @Property(float, notify=dataChanged)
    def groundSpeedKts(self) -> float:
        return self._ground_speed_kts

    @Property(bool, notify=dataChanged)
    def pathModeActive(self) -> bool:
        return self._path_mode_active


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)
    controller = VsdController()

    engine = QQmlApplicationEngine()
    engine.warnings.connect(lambda errs: [print("QML ERROR:", e.toString()) for e in errs])
    engine.rootContext().setContextProperty("vsdController", controller)

    qml_path = Path(__file__).resolve().parent / "VsdWidget.qml"
    engine.load(QUrl.fromLocalFile(str(qml_path)))

    if not engine.rootObjects():
        controller.shutdown()
        sys.exit(-1)

    app.aboutToQuit.connect(controller.shutdown)
    sys.exit(app.exec())