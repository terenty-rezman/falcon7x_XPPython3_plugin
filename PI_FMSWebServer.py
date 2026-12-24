# -*- coding: utf-8 -*-

"""
X-Plane 11
XPPython3 3.1.5
Python 3.10

FMS Web Server

Architecture:

    HTTP thread -> thread-safe request queue -> X-Plane flight loop
                                      <- response queue

IMPORTANT:
    No X-Plane API is called from the HTTP thread.
"""

import json
import math
import os
import queue
import threading
from functools import partial
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from XPPython3 import xp

# ============================================================
# Configuration
# ============================================================
HOST = "0.0.0.0"
PORT = 8201

FMS_UPDATE_INTERVAL = 0.20
XPLANE_REQUEST_TIMEOUT = 10.0
MAX_HTTP_BODY_SIZE = 64 * 1024

TERRAIN_PROBE_COUNT = 50
TERRAIN_HEADING_DISTANCE_NM = 40.0

METERS_TO_FEET = 3.28084
MPS_TO_KTS = 1.943844
NM_TO_METERS = 1852.0
EARTH_RADIUS_M = 6371000.0


class XPlaneRequest:
    def __init__(self, function):
        self.function = function
        self.response = queue.Queue(maxsize=1)


xplane_requests = queue.Queue()
processed_request_count = 0

terrain_probe = None
dr_ac_lat = None
dr_ac_lon = None
dr_ac_psi = None
dr_ac_hpath = None
dr_ac_alt_ft = None
dr_ac_asel_ft = None
dr_ac_vs_fpm = None
dr_ac_gs_mps = None
dr_ac_vnav_stat = None


# ============================================================
# Navigation type
# ============================================================
def nav_type_to_string(nav_type):
    mapping = {
        xp.Nav_Unknown: "unknown",
        xp.Nav_Airport: "airport",
        xp.Nav_NDB: "ndb",
        xp.Nav_VOR: "vor",
        xp.Nav_ILS: "ils",
        xp.Nav_Localizer: "localizer",
        xp.Nav_GlideSlope: "glideslope",
        xp.Nav_OuterMarker: "outer_marker",
        xp.Nav_MiddleMarker: "middle_marker",
        xp.Nav_InnerMarker: "inner_marker",
        xp.Nav_Fix: "fix",
        xp.Nav_DME: "dme",
        xp.Nav_LatLon: "latlon",
    }
    return mapping.get(nav_type, str(nav_type))


# ============================================================
# Read FMS
#
# THIS FUNCTION MUST ONLY BE CALLED FROM THE
# X-PLANE THREAD.
# ============================================================
def read_fms_from_xplane():
    count = xp.countFMSEntries()
    destination_index = xp.getDestinationFMSEntry()

    waypoints = []
    for index in range(count):
        info = xp.getFMSEntryInfo(index)
        waypoint = {
            "index": index,
            "id": info.navAidID,
            "type": nav_type_to_string(info.type),
            "nav_ref": info.ref,
            "altitude_ft": info.altitude,
            "latitude": info.lat,
            "longitude": info.lon,
            "destination": (index == destination_index)
        }
        waypoints.append(waypoint)

    return {
        "valid": True,
        "count": count,
        "destination_index": destination_index,
        "waypoints": waypoints
    }


# ============================================================
# Read Terrain Profile & Aircraft Telemetry
#
# THESE FUNCTIONS MUST ONLY BE CALLED FROM THE
# X-PLANE THREAD.
# ============================================================
def _haversine_distance_m(lat1, lon1, lat2, lon2):
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)

    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(dlambda / 2.0) ** 2)
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_M * c


def _destination_latlon(lat, lon, bearing_deg, distance_m):
    angular_dist = distance_m / EARTH_RADIUS_M
    bearing = math.radians(bearing_deg)
    phi1 = math.radians(lat)
    lambda1 = math.radians(lon)

    sin_phi1 = math.sin(phi1)
    cos_phi1 = math.cos(phi1)
    sin_ad = math.sin(angular_dist)
    cos_ad = math.cos(angular_dist)

    phi2 = math.asin(
        max(-1.0, min(1.0, sin_phi1 * cos_ad + cos_phi1 * sin_ad * math.cos(bearing)))
    )
    lambda2 = lambda1 + math.atan2(
        math.sin(bearing) * sin_ad * cos_phi1,
        cos_ad - sin_phi1 * math.sin(phi2)
    )

    dest_lat = math.degrees(phi2)
    dest_lon = ((math.degrees(lambda2) + 540.0) % 360.0) - 180.0
    return dest_lat, dest_lon


def _intermediate_latlon(lat1, lon1, lat2, lon2, fraction):
    if fraction <= 0.0:
        return lat1, lon1
    if fraction >= 1.0:
        return lat2, lon2

    phi1 = math.radians(lat1)
    lambda1 = math.radians(lon1)
    phi2 = math.radians(lat2)
    lambda2 = math.radians(lon2)

    dphi = phi2 - phi1
    dlambda = lambda2 - lambda1
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(dlambda / 2.0) ** 2)
    )
    delta = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))

    if delta < 1e-9:
        return (
            lat1 + (lat2 - lat1) * fraction,
            lon1 + (lon2 - lon1) * fraction
        )

    sin_delta = math.sin(delta)
    coeff_a = math.sin((1.0 - fraction) * delta) / sin_delta
    coeff_b = math.sin(fraction * delta) / sin_delta

    x = coeff_a * math.cos(phi1) * math.cos(lambda1) + coeff_b * math.cos(phi2) * math.cos(lambda2)
    y = coeff_a * math.cos(phi1) * math.sin(lambda1) + coeff_b * math.cos(phi2) * math.sin(lambda2)
    z = coeff_a * math.sin(phi1) + coeff_b * math.sin(phi2)

    lat_res = math.degrees(math.atan2(z, math.hypot(x, y)))
    lon_res = math.degrees(math.atan2(y, x))
    return lat_res, lon_res


def _get_aircraft_telemetry():
    global dr_ac_lat, dr_ac_lon, dr_ac_psi, dr_ac_hpath
    global dr_ac_alt_ft, dr_ac_asel_ft, dr_ac_vs_fpm, dr_ac_gs_mps, dr_ac_vnav_stat

    if dr_ac_lat is None:
        dr_ac_lat = xp.findDataRef("sim/flightmodel/position/latitude")
    if dr_ac_lon is None:
        dr_ac_lon = xp.findDataRef("sim/flightmodel/position/longitude")
    if dr_ac_psi is None:
        dr_ac_psi = xp.findDataRef("sim/flightmodel/position/psi")
    if dr_ac_hpath is None:
        dr_ac_hpath = xp.findDataRef("sim/flightmodel/position/hpath")
    if dr_ac_alt_ft is None:
        dr_ac_alt_ft = xp.findDataRef("sim/cockpit2/gauges/indicators/altitude_ft_pilot")
    if dr_ac_asel_ft is None:
        dr_ac_asel_ft = xp.findDataRef("sim/cockpit2/autopilot/altitude_dial_ft")
    if dr_ac_vs_fpm is None:
        dr_ac_vs_fpm = xp.findDataRef("sim/flightmodel/position/vh_ind_fpm")
    if dr_ac_gs_mps is None:
        dr_ac_gs_mps = xp.findDataRef("sim/flightmodel/position/groundspeed")
    if dr_ac_vnav_stat is None:
        dr_ac_vnav_stat = xp.findDataRef("sim/cockpit2/autopilot/vnav_status")

    if not dr_ac_lat or not dr_ac_lon:
        raise RuntimeError("Aircraft position datarefs unavailable")

    lat = xp.getDatad(dr_ac_lat)
    lon = xp.getDatad(dr_ac_lon)
    heading = xp.getDataf(dr_ac_psi) if dr_ac_psi else 0.0
    gs_mps = xp.getDataf(dr_ac_gs_mps) if dr_ac_gs_mps else 0.0
    track = xp.getDataf(dr_ac_hpath) if (dr_ac_hpath and gs_mps > 2.5) else heading
    alt_ft = xp.getDataf(dr_ac_alt_ft) if dr_ac_alt_ft else 0.0
    asel_ft = xp.getDataf(dr_ac_asel_ft) if dr_ac_asel_ft else alt_ft
    vs_fpm = xp.getDataf(dr_ac_vs_fpm) if dr_ac_vs_fpm else 0.0
    vnav_active = bool(xp.getDatai(dr_ac_vnav_stat) > 0) if dr_ac_vnav_stat else False

    return {
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "heading_deg": round(heading, 1),
        "track_deg": round(track, 1),
        "altitude_ft": round(alt_ft, 1),
        "selected_alt_ft": round(asel_ft, 1),
        "vs_fpm": round(vs_fpm, 1),
        "gs_kts": round(gs_mps * MPS_TO_KTS, 1),
        "vnav_path_active": vnav_active
    }


def _probe_elevation_at(lat, lon):
    global terrain_probe

    if terrain_probe is None:
        terrain_probe = xp.createProbe(xp.ProbeY)

    local_x, local_y, local_z = xp.worldToLocal(lat, lon, 10000.0)
    info = xp.probeTerrainXYZ(terrain_probe, local_x, local_y, local_z)

    if info.result != xp.ProbeHitTerrain:
        return None, None

    _, _, elevation_m = xp.localToWorld(
        info.locationX,
        info.locationY,
        info.locationZ
    )
    return round(elevation_m, 2), round(elevation_m * METERS_TO_FEET, 2)


def _clip_vertices_to_range(vertices, max_dist_m):
    if len(vertices) < 2 or max_dist_m <= 0.0:
        return vertices

    clipped = [vertices[0]]
    acc_m = 0.0

    for i in range(len(vertices) - 1):
        lat1, lon1 = vertices[i]
        lat2, lon2 = vertices[i + 1]
        seg_m = _haversine_distance_m(lat1, lon1, lat2, lon2)
        if seg_m <= 0.0:
            continue

        if acc_m + seg_m >= max_dist_m:
            remain_m = max_dist_m - acc_m
            frac = remain_m / seg_m
            end_lat, end_lon = _intermediate_latlon(lat1, lon1, lat2, lon2, frac)
            clipped.append((end_lat, end_lon))
            return clipped

        clipped.append((lat2, lon2))
        acc_m += seg_m

    return clipped


def _sample_polyline_terrain(vertices, mode, telemetry):
    segments = []
    total_dist_m = 0.0

    for i in range(len(vertices) - 1):
        lat1, lon1 = vertices[i]
        lat2, lon2 = vertices[i + 1]
        seg_len_m = _haversine_distance_m(lat1, lon1, lat2, lon2)
        if seg_len_m > 0.0:
            segments.append((lat1, lon1, lat2, lon2, total_dist_m, seg_len_m))
            total_dist_m += seg_len_m

    points = []
    seg_idx = 0

    for idx in range(TERRAIN_PROBE_COUNT):
        if TERRAIN_PROBE_COUNT > 1 and total_dist_m > 0.0:
            target_dist_m = total_dist_m * (idx / (TERRAIN_PROBE_COUNT - 1))
        else:
            target_dist_m = 0.0

        if not segments:
            lat, lon = vertices[0]
        else:
            while seg_idx < len(segments) - 1 and target_dist_m > (segments[seg_idx][4] + segments[seg_idx][5]):
                seg_idx += 1

            lat1, lon1, lat2, lon2, seg_start_m, seg_len_m = segments[seg_idx]
            frac = (target_dist_m - seg_start_m) / seg_len_m if seg_len_m > 0.0 else 0.0
            lat, lon = _intermediate_latlon(lat1, lon1, lat2, lon2, frac)

        elev_m, elev_ft = _probe_elevation_at(lat, lon)
        points.append({
            "index": idx,
            "dist_nm": round(target_dist_m / NM_TO_METERS, 3),
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "elevation_m": elev_m,
            "elevation_ft": elev_ft
        })

    return {
        "status": "ok",
        "mode": mode,
        "total_distance_nm": round(total_dist_m / NM_TO_METERS, 3),
        "aircraft": telemetry,
        "points": points
    }


def read_terrain_heading_from_xplane(distance_nm=TERRAIN_HEADING_DISTANCE_NM):
    telemetry = _get_aircraft_telemetry()
    end_lat, end_lon = _destination_latlon(
        telemetry["lat"],
        telemetry["lon"],
        telemetry["track_deg"],
        distance_nm * NM_TO_METERS
    )
    return _sample_polyline_terrain(
        [(telemetry["lat"], telemetry["lon"]), (end_lat, end_lon)],
        mode="heading",
        telemetry=telemetry
    )


def read_terrain_route_from_xplane(max_range_nm=TERRAIN_HEADING_DISTANCE_NM):
    count = xp.countFMSEntries()
    if count <= 0:
        return read_terrain_heading_from_xplane(max_range_nm)

    dest_index = xp.getDestinationFMSEntry()
    start_index = dest_index if 0 <= dest_index < count else 0

    telemetry = _get_aircraft_telemetry()
    vertices = [(telemetry["lat"], telemetry["lon"])]

    for index in range(start_index, count):
        info = xp.getFMSEntryInfo(index)
        if abs(info.lat) < 0.001 and abs(info.lon) < 0.001:
            continue
        vertices.append((info.lat, info.lon))

    if len(vertices) < 2:
        return read_terrain_heading_from_xplane(max_range_nm)

    clipped_vertices = _clip_vertices_to_range(vertices, max_range_nm * NM_TO_METERS)
    return _sample_polyline_terrain(
        clipped_vertices,
        mode="route",
        telemetry=telemetry
    )


def fms_directory():
    return os.path.normpath(
        os.path.join(
            xp.getSystemPath(),
            "Output",
            "FMS plans"
        )
    )


def list_fms_files_from_xplane():
    directory = fms_directory()
    if not os.path.isdir(directory):
        return []

    return sorted(
        name for name in os.listdir(directory)
        if name.lower().endswith(".fms")
        and os.path.isfile(os.path.join(directory, name))
    )


def get_fms_files_from_xplane():
    return {"files": list_fms_files_from_xplane()}


def parse_fms_file(path):
    entries = []
    with open(path, "r", encoding="utf-8-sig") as fms_file:
        for line in fms_file:
            fields = line.strip().split()
            if len(fields) < 8 or not fields[0].isdigit():
                continue

            try:
                entries.append({
                    "latitude": float(fields[-3]),
                    "longitude": float(fields[-2]),
                    "altitude": int(float(fields[-1]))
                })
            except ValueError:
                continue

    if not entries:
        raise ValueError("The FMS file contains no valid entries")
    return entries


def load_fms_file_from_xplane(filename):
    if os.path.basename(filename) != filename:
        raise ValueError("Invalid FMS filename")

    path = os.path.realpath(os.path.join(fms_directory(), filename))
    directory = os.path.realpath(fms_directory())
    if os.path.commonpath([path, directory]) != directory:
        raise ValueError("Invalid FMS filename")
    if not os.path.isfile(path) or not filename.lower().endswith(".fms"):
        raise FileNotFoundError(filename)

    with open(path, "rb") as fms_file:
        plan_data = fms_file.read()

    load_fms = getattr(xp, "loadFMSFlightPlan", None)
    if load_fms is not None:
        load_fms(0, plan_data, len(plan_data))
        return {
            "loaded": True,
            "file": filename
        }

    entries = parse_fms_file(path)
    current_count = xp.countFMSEntries()
    for index in range(current_count - 1, -1, -1):
        xp.clearFMSEntry(index)

    for index, entry in enumerate(entries):
        xp.setFMSEntryLatLon(
            index,
            entry["latitude"],
            entry["longitude"],
            entry["altitude"]
        )

    return {
        "loaded": True,
        "file": filename,
        "count": len(entries)
    }


def submit_xplane_request(function):
    request = XPlaneRequest(function)
    try:
        xplane_requests.put(request, timeout=XPLANE_REQUEST_TIMEOUT)
    except queue.Full:
        raise RuntimeError("X-Plane request queue is full")

    try:
        result = request.response.get(timeout=XPLANE_REQUEST_TIMEOUT)
    except queue.Empty:
        raise TimeoutError("X-Plane did not process the request in time")

    if isinstance(result, Exception):
        raise result
    return result


# ============================================================
# X-Plane flight loop
# ============================================================
def fms_update_callback(
        since_last,
        elapsed_time,
        counter,
        refcon):

    global processed_request_count
    while True:
        try:
            request = xplane_requests.get_nowait()
        except queue.Empty:
            break

        try:
            request.response.put(request.function())
        except Exception as e:
            request.response.put(e)
            xp.log(
                "[FMS Web Server] "
                "X-Plane request error: {}".format(e)
            )
        processed_request_count += 1

    return FMS_UPDATE_INTERVAL


# ============================================================
# HTTP Request Handler
# ============================================================
class FMSRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def send_json(self, data, status=200):
        body = json.dumps(
            data,
            ensure_ascii=False,
            indent=2
        ).encode("utf-8")

        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.end_headers()
        self.wfile.write(body)

    def request_from_xplane(self, function):
        try:
            return submit_xplane_request(function)
        except FileNotFoundError:
            self.send_json({"error": "fms_file_not_found"}, status=404)
        except (ValueError, TypeError) as e:
            self.send_json({"error": "invalid_request", "message": str(e)}, status=400)
        except (RuntimeError, TimeoutError) as e:
            self.send_json({"error": "xplane_unavailable", "message": str(e)}, status=503)
        return None

    def _parse_range_param(self, query, param_name, default_val):
        if param_name not in query:
            return default_val
        val = float(query[param_name][0])
        if not math.isfinite(val) or val <= 0.0 or val > 1000.0:
            raise ValueError(f"{param_name} must be between 0 and 1000")
        return val

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/":
            self.send_json({
                "service": "X-Plane FMS Web Server",
                "version": "1.1",
                "xppython3": "3.1.5",
                "endpoints": [
                    "GET /",
                    "GET /health",
                    "GET /fms",
                    "GET /fms/files",
                    "POST /fms/load",
                    "GET /terrain/route",
                    "GET /terrain/heading"
                ]
            })
            return

        if path == "/health":
            self.send_json({
                "status": "ok",
                "cache_version": processed_request_count,
                "pending_requests": xplane_requests.qsize(),
                "processed_requests": processed_request_count
            })
            return

        if path == "/fms":
            data = self.request_from_xplane(read_fms_from_xplane)
            if data is not None:
                self.send_json(data)
            return

        if path == "/fms/files":
            data = self.request_from_xplane(get_fms_files_from_xplane)
            if data is not None:
                self.send_json(data)
            return

        if path == "/terrain/route":
            try:
                range_nm = self._parse_range_param(query, "range_nm", TERRAIN_HEADING_DISTANCE_NM)
            except ValueError as e:
                self.send_json({"error": "invalid_request", "message": str(e)}, status=400)
                return

            data = self.request_from_xplane(
                partial(read_terrain_route_from_xplane, range_nm)
            )
            if data is not None:
                self.send_json(data)
            return

        if path == "/terrain/heading":
            try:
                distance_nm = self._parse_range_param(query, "distance_nm", TERRAIN_HEADING_DISTANCE_NM)
            except ValueError as e:
                self.send_json({"error": "invalid_request", "message": str(e)}, status=400)
                return

            data = self.request_from_xplane(
                partial(read_terrain_heading_from_xplane, distance_nm)
            )
            if data is not None:
                self.send_json(data)
            return

        self.send_json({"error": "not_found"}, status=404)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/fms/load":
            self.send_json({"error": "not_found"}, status=404)
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json({"error": "invalid_content_length"}, status=400)
            return
        if content_length <= 0 or content_length > MAX_HTTP_BODY_SIZE:
            self.send_json({"error": "invalid_body_size"}, status=400)
            return

        try:
            body = self.rfile.read(content_length)
            payload = json.loads(body.decode("utf-8"))
            filename = payload["file"]
            if not isinstance(filename, str):
                raise TypeError("file must be a string")
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError):
            self.send_json({"error": "invalid_json"}, status=400)
            return

        result = self.request_from_xplane(
            partial(load_fms_file_from_xplane, filename)
        )
        if result is not None:
            self.send_json(result)


# ============================================================
# HTTP server
# ============================================================
class FMSHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


http_server = None
http_thread = None


def start_http_server():
    global http_server, http_thread

    http_server = FMSHTTPServer((HOST, PORT), FMSRequestHandler)
    http_thread = threading.Thread(
        target=http_server.serve_forever,
        name="FMS-HTTP-Server",
        daemon=True
    )
    http_thread.start()
    xp.log(
        "[FMS Web Server] "
        "HTTP server started at "
        "http://{}:{}".format(HOST, PORT)
    )


def stop_http_server():
    global http_server, http_thread

    if http_server is None:
        return

    xp.log("[FMS Web Server] Stopping HTTP server...")
    try:
        http_server.shutdown()
    except Exception as e:
        xp.log("[FMS Web Server] HTTP shutdown error: {}".format(e))

    try:
        http_server.server_close()
    except Exception as e:
        xp.log("[FMS Web Server] HTTP close error: {}".format(e))

    if http_thread is not None:
        http_thread.join(timeout=2.0)

    http_thread = None
    http_server = None
    xp.log("[FMS Web Server] HTTP server stopped")


# ============================================================
# XPPython3 plugin API
# ============================================================
flight_loop_registered = False


class PythonInterface:
    def XPluginStart(self):
        global flight_loop_registered, terrain_probe
        global dr_ac_lat, dr_ac_lon, dr_ac_psi, dr_ac_hpath
        global dr_ac_alt_ft, dr_ac_asel_ft, dr_ac_vs_fpm, dr_ac_gs_mps, dr_ac_vnav_stat

        name = "FMS Web Server"
        signature = "com.xplane.fms_webserver"
        description = "HTTP API exposing X-Plane FMS and VSD Terrain"
        xp.log("[FMS Web Server] Starting")

        terrain_probe = xp.createProbe(xp.ProbeY)
        dr_ac_lat = xp.findDataRef("sim/flightmodel/position/latitude")
        dr_ac_lon = xp.findDataRef("sim/flightmodel/position/longitude")
        dr_ac_psi = xp.findDataRef("sim/flightmodel/position/psi")
        dr_ac_hpath = xp.findDataRef("sim/flightmodel/position/hpath")
        dr_ac_alt_ft = xp.findDataRef("sim/cockpit2/gauges/indicators/altitude_ft_pilot")
        dr_ac_asel_ft = xp.findDataRef("sim/cockpit2/autopilot/altitude_dial_ft")
        dr_ac_vs_fpm = xp.findDataRef("sim/flightmodel/position/vh_ind_fpm")
        dr_ac_gs_mps = xp.findDataRef("sim/flightmodel/position/groundspeed")
        dr_ac_vnav_stat = xp.findDataRef("sim/cockpit2/autopilot/vnav_status")

        xp.registerFlightLoopCallback(
            fms_update_callback,
            interval=FMS_UPDATE_INTERVAL
        )
        flight_loop_registered = True

        try:
            start_http_server()
        except Exception as e:
            xp.log("[FMS Web Server] HTTP server start failed: {}".format(e))

        return name, signature, description

    def XPluginStop(self):
        global flight_loop_registered, terrain_probe
        global dr_ac_lat, dr_ac_lon, dr_ac_psi, dr_ac_hpath
        global dr_ac_alt_ft, dr_ac_asel_ft, dr_ac_vs_fpm, dr_ac_gs_mps, dr_ac_vnav_stat

        xp.log("[FMS Web Server] Stopping")
        stop_http_server()

        if flight_loop_registered:
            try:
                xp.unregisterFlightLoopCallback(fms_update_callback)
            except Exception as e:
                xp.log("[FMS Web Server] Flight loop unregister error: {}".format(e))
            flight_loop_registered = False

        if terrain_probe is not None:
            try:
                xp.destroyProbe(terrain_probe)
            except Exception as e:
                xp.log("[FMS Web Server] Terrain probe destroy error: {}".format(e))
            terrain_probe = None

        dr_ac_lat = None
        dr_ac_lon = None
        dr_ac_psi = None
        dr_ac_hpath = None
        dr_ac_alt_ft = None
        dr_ac_asel_ft = None
        dr_ac_vs_fpm = None
        dr_ac_gs_mps = None
        dr_ac_vnav_stat = None

        xp.log("[FMS Web Server] Stopped")

    def XPluginEnable(self):
        return 1

    def XPluginDisable(self):
        pass

    def XPluginReceiveMessage(self, inFromWho, inMessage, inParam):
        pass