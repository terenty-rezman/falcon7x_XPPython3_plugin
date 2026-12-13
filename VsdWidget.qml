import QtQuick
import QtQuick.Window

Window {
    id: root
    width: 740
    height: 195
    visible: true
    title: "VSD - Falcon 7X EASy"
    color: "#7B7B7B"

    property bool modeMenuOpen: false
    property string demoMode: "AUTO"

    Connections {
        target: vsdController
        function onDataChanged() {
            vsdCanvas.requestPaint()
        }
    }

    onModeMenuOpenChanged: vsdCanvas.requestPaint()
    onDemoModeChanged: vsdCanvas.requestPaint()

    Canvas {
        id: vsdCanvas
        anchors.fill: parent
        antialiasing: true

        MouseArea {
            anchors.fill: parent
            onWheel: function(wheel) {
                // По CODDE 1 (02-34_1-28-06) переменный масштаб задаётся по горизонтали (Xrange)
                if (vsdController && vsdController.stepRange) {
                    vsdController.stepRange(wheel.angleDelta.y)
                }
            }

            onClicked: function(mouse) {
                var sx = width / 740.0
                var sy = height / 195.0
                var plotX = Math.round(92 * sx)
                var frameRight = Math.round(62 * sx)
                var plotW = Math.max(20, width - plotX - frameRight)

                var btnX = plotX + plotW + Math.round(10 * sx)
                var btnY = Math.round(8 * sy)
                var btnW = Math.round(42 * sx)
                var btnH = Math.round(124 * sy)

                if (root.modeMenuOpen) {
                    var menuW = Math.round(196 * sx)
                    var menuH = Math.round(96 * sy)
                    var menuX = btnX - menuW - Math.round(4 * sx)
                    var menuY = btnY + Math.round(2 * sy)

                    if (mouse.x >= menuX && mouse.x <= menuX + menuW &&
                        mouse.y >= menuY && mouse.y <= menuY + menuH) {
                        var rowIdx = Math.floor((mouse.y - menuY) / (menuH / 3.0))
                        var chosen = (rowIdx === 0) ? "AUTO" : (rowIdx === 1 ? "TRK" : "FPL")
                        root.demoMode = chosen
                        if (vsdController && vsdController.setSelectedMode) {
                            vsdController.setSelectedMode(chosen)
                        }
                        root.modeMenuOpen = false
                        return
                    }
                    root.modeMenuOpen = false
                    return
                }

                if (mouse.x >= btnX - 4 && mouse.x <= btnX + btnW + 4 &&
                    mouse.y >= btnY - 4 && mouse.y <= btnY + btnH + 4) {
                    root.modeMenuOpen = true
                }
            }
        }

        onPaint: {
            var ctx = getContext("2d")
            var w = width
            var h = height

            var sx = w / 740.0
            var sy = h / 195.0
            var sc = Math.min(sx, sy)

            // 1. Образующий серый фон EASy (#7B7B7B)
            ctx.clearRect(0, 0, w, h)
            ctx.fillStyle = "#7B7B7B"
            ctx.fillRect(0, 0, w, h)

            var frameLeft = Math.round(92 * sx)
            var frameRight = Math.round(62 * sx)
            var frameTop = 0
            var frameBottom = Math.round(22 * sy)

            var plotX = frameLeft
            var plotY = frameTop
            var plotW = Math.max(20, w - frameLeft - frameRight)
            var plotH = Math.max(20, h - frameTop - frameBottom)

            // 2. Чёрное поле графика
            ctx.fillStyle = "#000000"
            ctx.fillRect(plotX, plotY, plotW, plotH)

            // Левая голубая кромка окна
            ctx.fillStyle = "#0099FF"
            ctx.fillRect(0, 0, Math.max(2, Math.round(3 * sx)), h)

            // Белая вертикальная разделительная линия между графиком и правой панелью
            ctx.strokeStyle = "#E6E6E6"
            ctx.lineWidth = Math.max(1.0, 1.4 * sc)
            ctx.beginPath()
            ctx.moveTo(plotX + plotW + 0.5, 0)
            ctx.lineTo(plotX + plotW + 0.5, h)
            ctx.stroke()

            // 3. Чтение данных из контроллера
            var hasCtrl = (typeof vsdController !== "undefined" && vsdController !== null && vsdController.connected)
            var rangeNm = (typeof vsdController !== "undefined" && vsdController !== null)
                          ? Math.max(1.0, vsdController.rangeNm)
                          : 22.0
            var curAlt = hasCtrl ? vsdController.currentAltFt : 5500.0
            var selAlt = hasCtrl ? vsdController.selectedAltFt : 5500.0
            var vsFpm = hasCtrl ? vsdController.verticalSpeedFpm : 0.0
            var gsKts = hasCtrl ? Math.max(0.0, vsdController.groundSpeedKts) : 240.0
            var fms = hasCtrl ? vsdController.fmsProfile : []

            var selMode = hasCtrl ? vsdController.selectedMode : root.demoMode
            var effMode = hasCtrl
                          ? vsdController.effectiveMode
                          : (root.demoMode === "AUTO" ? "ATRK" : root.demoMode)
            var showAc = hasCtrl ? vsdController.showAirplane : (root.demoMode !== "FPL")
            var isBlank = hasCtrl ? vsdController.blankDisplay : false

            var terrain = []
            if (hasCtrl) {
                terrain = vsdController.terrainPoints
            } else {
                var demoElevs = [950, 980, 1020, 1050, 1680, 1150, 1320, 1480, 1100, 1150, 1100, 1380, 1200, 1350, 1880, 2620, 2450, 3050]
                for (var di = 0; di < demoElevs.length; di++) {
                    terrain.push({
                        dist_nm: (di / (demoElevs.length - 1)) * rangeNm,
                        elevation_ft: demoElevs[di],
                        valid: true
                    })
                }
            }

            // 4. ВЕРТИКАЛЬНАЯ ШКАЛА СТРОГО ПО CODDE 1 (02-34_1-28-06 / -07 / -08)
            var altStep = (curAlt > 18000.0) ? 5000.0 : 3000.0
            var altSpan = altStep * 3.4

            var refAlt = curAlt
            if (!showAc && fms.length > 0 && fms[0].altitude_ft > 0) {
                refAlt = fms[0].altitude_ft
            }

            var minAlt = Math.max(0.0, refAlt - altSpan * 0.28)
            var maxAlt = minAlt + altSpan

            function xFromNm(nm) {
                var clamped = Math.min(rangeNm, Math.max(0.0, nm))
                return plotX + (clamped / rangeNm) * plotW
            }

            function yFromAlt(alt) {
                var ratio = (alt - minAlt) / Math.max(1.0, (maxAlt - minAlt))
                return plotY + plotH - (ratio * plotH)
            }

            function drawEasyAltText(val, rightX, centerY, bigPx, smallPx, color, isScaleLabel) {
                var rounded = Math.max(0, Math.round(val))
                var thousands = Math.floor(rounded / 1000)
                var remainder = rounded % 1000
                var smallStr = (isScaleLabel && remainder === 0)
                               ? "0"
                               : ("000" + remainder).slice(-3)

                ctx.fillStyle = color
                ctx.textBaseline = "middle"

                ctx.font = "bold " + Math.round(smallPx) + "px Arial"
                ctx.textAlign = "right"
                var smallW = ctx.measureText(smallStr).width
                ctx.fillText(smallStr, rightX, centerY + (bigPx - smallPx) * 0.16)

                ctx.font = "bold " + Math.round(bigPx) + "px Arial"
                ctx.fillText(thousands.toString(), rightX - smallW - 1, centerY)
            }

            // 5. Вертикальные линии сетки дистанции (Xquarter, Xcenter)
            ctx.save()
            ctx.strokeStyle = "#3A3A3A"
            ctx.lineWidth = 1.0
            var gridMarks = [rangeNm * 0.25, rangeNm * 0.5]
            for (var gm = 0; gm < gridMarks.length; gm++) {
                var gx = Math.round(xFromNm(gridMarks[gm])) + 0.5
                ctx.beginPath()
                ctx.moveTo(gx, plotY)
                ctx.lineTo(gx, plotY + plotH)
                ctx.stroke()
            }
            ctx.restore()

            // Позиция барабана текущей высоты (ограничена полем графика)
            var drumH = Math.round(38 * sy)
            var drumAcY = Math.min(plotY + plotH - drumH * 0.52, Math.max(plotY + drumH * 0.52, yFromAlt(curAlt)))

            // 6. Левая шкала высот (засечки и 3–4 скользящие подписи без перекрытия барабаном)
            var scaleBigPx = 22 * sc
            var scaleSmallPx = 14 * sc

            ctx.save()
            ctx.beginPath()
            ctx.rect(0, plotY, plotX + 2, plotH + 2)
            ctx.clip()

            var firstMajor = Math.max(0.0, Math.floor(minAlt / altStep) * altStep)
            for (var maj = firstMajor; maj <= maxAlt + altStep; maj += altStep) {
                var yMaj = Math.round(yFromAlt(maj)) + 0.5
                if (yMaj < plotY + 2 || yMaj > plotY + plotH + 2) continue

                ctx.strokeStyle = "#FFFFFF"
                ctx.lineWidth = Math.max(1.2, 1.5 * sc)
                ctx.beginPath()
                ctx.moveTo(plotX - 7 * sx, yMaj)
                ctx.lineTo(plotX, yMaj)
                ctx.stroke()

                // Разрешаем подпись до самой нижней оси (plotY + plotH + 2),
                // но если она у самого дна — чуть сдвигаем текст вверх, чтобы не обрезался
                var fitsVertically = (yMaj >= plotY + 10 * sy) && (yMaj <= plotY + plotH + 2)
                var overlapsDrum = (!isBlank && showAc && Math.abs(yMaj - drumAcY) < (drumH * 0.65))

                if (fitsVertically && !overlapsDrum) {
                    var labelY = Math.min(plotY + plotH - 7 * sy, yMaj)
                    drawEasyAltText(maj, plotX - 18 * sx, labelY, scaleBigPx, scaleSmallPx, "#FFFFFF", true)
                }
            }

            var halfStep = altStep * 0.5
            var firstMinor = Math.max(halfStep, Math.floor(minAlt / altStep) * altStep + halfStep)
            for (var minTick = firstMinor; minTick <= maxAlt + halfStep; minTick += altStep) {
                var yMin = Math.round(yFromAlt(minTick)) + 0.5
                if (yMin < plotY + 2 || yMin > plotY + plotH - 2) continue

                ctx.strokeStyle = "#FFFFFF"
                ctx.lineWidth = Math.max(1.0, 1.3 * sc)
                ctx.beginPath()
                ctx.moveTo(plotX - 4 * sx, yMin)
                ctx.lineTo(plotX, yMin)
                ctx.stroke()
            }
            ctx.restore()

            if (!isBlank) {
                // 7. Полигон рельефа по CODDE 1 (02-34_1-28-08)
                if (terrain.length > 1) {
                    var baseY = plotY + plotH
                    var groundElevUnderAc = (terrain[0].valid) ? terrain[0].elevation_ft : 0.0
                    var ownAglFt = curAlt - groundElevUnderAc
                    var airborneAlertActive = showAc && (ownAglFt >= 30.0)

                    ctx.save()
                    ctx.beginPath()
                    ctx.rect(plotX, plotY, plotW, plotH)
                    ctx.clip()

                    for (var t = 0; t < terrain.length - 1; t++) {
                        var p1 = terrain[t]
                        var p2 = terrain[t + 1]
                        if (!p1.valid || !p2.valid) continue
                        if (p1.dist_nm > rangeNm) break

                        var x1 = xFromNm(p1.dist_nm)
                        var x2 = xFromNm(p2.dist_nm)
                        var y1 = yFromAlt(p1.elevation_ft)
                        var y2 = yFromAlt(p2.elevation_ft)
                        var maxSegElev = Math.max(p1.elevation_ft, p2.elevation_ft)
                        var clearance = curAlt - maxSegElev

                        var midDistNm = 0.5 * (p1.dist_nm + p2.dist_nm)
                        var nearRunway = false
                        if (fms.length > 0) {
                            if (Math.abs(midDistNm - fms[0].dist_nm) <= 2.5 ||
                                Math.abs(midDistNm - fms[fms.length - 1].dist_nm) <= 2.5) {
                                nearRunway = true
                            }
                        }

                        var segColor = "#938F26"
                        if (airborneAlertActive && !nearRunway) {
                            if (clearance < 1000.0) segColor = "#E61919"
                            else if (clearance < 2000.0) segColor = "#E6D800"
                        }

                        ctx.fillStyle = segColor
                        ctx.beginPath()
                        ctx.moveTo(x1, baseY + 10)
                        ctx.lineTo(x1, y1)
                        ctx.lineTo(x2, y2)
                        ctx.lineTo(x2, baseY + 10)
                        ctx.closePath()
                        ctx.fill()
                    }

                    // Штриховка (crosshatch) на участках без данных рельефа
                    ctx.strokeStyle = "#938F26"
                    ctx.lineWidth = 1.6
                    for (var u = 0; u < terrain.length - 1; u++) {
                        if (terrain[u].dist_nm > rangeNm) break
                        if (!terrain[u].valid || !terrain[u + 1].valid) {
                            var gx1 = xFromNm(terrain[u].dist_nm)
                            var gx2 = xFromNm(terrain[u + 1].dist_nm)
                            ctx.beginPath()
                            ctx.moveTo(gx1, baseY - 1)
                            ctx.lineTo(gx2, baseY - 1)
                            ctx.stroke()
                            for (var hx = gx1; hx < gx2; hx += 6) {
                                ctx.beginPath()
                                ctx.moveTo(hx, baseY)
                                ctx.lineTo(hx + 5, baseY - 7)
                                ctx.stroke()
                            }
                        }
                    }
                    ctx.restore()
                }

                // 8. Заданная высота ASEL: маркер (bug) на оси Y, пунктирная линия и рамка справа
                var rawYSel = yFromAlt(selAlt)
                var ySel = Math.min(plotY + plotH - 2, Math.max(plotY + 2, rawYSel))

                // Пунктирная линия ASEL
                ctx.save()
                ctx.strokeStyle = "#FF66FF"
                ctx.lineWidth = Math.max(2.2, 3.0 * sc)
                ctx.setLineDash([Math.round(7 * sx), Math.round(7 * sx)])
                ctx.beginPath()
                ctx.moveTo(plotX, ySel)
                ctx.lineTo(plotX + plotW, ySel)
                ctx.stroke()
                ctx.restore()

                // Малиновый маркер ASEL (altitude bug) строго на уровне ySel по левой стороне оси Y
                ctx.save()
                ctx.beginPath()
                ctx.rect(plotX - 16 * sx, plotY, 16 * sx, plotH)
                ctx.clip()
                ctx.fillStyle = "#FF66FF"
                ctx.beginPath()
                ctx.moveTo(plotX, ySel - 11 * sy)
                ctx.lineTo(plotX - 9 * sx, ySel - 11 * sy)
                ctx.lineTo(plotX - 9 * sx, ySel - 4 * sy)
                ctx.lineTo(plotX - 3 * sx, ySel)
                ctx.lineTo(plotX - 9 * sx, ySel + 4 * sy)
                ctx.lineTo(plotX - 9 * sx, ySel + 11 * sy)
                ctx.lineTo(plotX, ySel + 11 * sy)
                ctx.closePath()
                ctx.fill()
                ctx.restore()

                // Рамка значения ASEL справа
                var selBoxW = Math.round(64 * sx)
                var selBoxH = Math.round(28 * sy)
                var selBoxX = plotX + plotW - selBoxW - Math.round(4 * sx)
                var selBoxY = (rawYSel < plotY + selBoxH + 8)
                              ? (ySel + Math.round(5 * sy))
                              : Math.max(plotY + 3, ySel - selBoxH - Math.round(5 * sy))

                ctx.fillStyle = "#000000"
                ctx.fillRect(selBoxX, selBoxY, selBoxW, selBoxH)
                ctx.strokeStyle = "#FF66FF"
                ctx.lineWidth = Math.max(1.1, 1.4 * sc)
                ctx.strokeRect(selBoxX, selBoxY, selBoxW, selBoxH)
                drawEasyAltText(selAlt, selBoxX + selBoxW - 4 * sx, selBoxY + selBoxH / 2 + 1, 21 * sc, 13 * sc, "#FF66FF", false)

                // 9. Вертикальный профиль маршрута FMS (в режимах AFPL и FPL)
                if (fms.length > 0 && (effMode === "AFPL" || effMode === "FPL")) {
                    ctx.save()
                    ctx.beginPath()
                    ctx.rect(plotX, plotY, plotW, plotH)
                    ctx.clip()

                    for (var f = 0; f < fms.length; f++) {
                        var d0 = (f === 0) ? 0.0 : fms[f - 1].dist_nm
                        var a0 = (f === 0) ? curAlt : (fms[f - 1].altitude_ft > 0 ? fms[f - 1].altitude_ft : curAlt)
                        var d1 = fms[f].dist_nm
                        var a1 = (fms[f].altitude_ft > 0) ? fms[f].altitude_ft : curAlt

                        if (d0 >= rangeNm) break

                        var drawD1 = d1
                        var drawA1 = a1
                        if (d1 > rangeNm && (d1 - d0) > 0.001) {
                            var frac = (rangeNm - d0) / (d1 - d0)
                            drawD1 = rangeNm
                            drawA1 = a0 + (a1 - a0) * frac
                        }

                        ctx.strokeStyle = (f === 0) ? "#FF33FF" : "#FFFFFF"
                        ctx.lineWidth = 1.8
                        ctx.beginPath()
                        ctx.moveTo(xFromNm(d0), yFromAlt(a0))
                        ctx.lineTo(xFromNm(drawD1), yFromAlt(drawA1))
                        ctx.stroke()
                    }

                    ctx.font = "bold " + Math.round(10 * sc) + "px Arial"
                    ctx.textAlign = "center"
                    ctx.textBaseline = "bottom"

                    for (var m = 0; m < fms.length; m++) {
                        if (fms[m].dist_nm > rangeNm) break
                        var mx = xFromNm(fms[m].dist_nm)
                        var my = yFromAlt(fms[m].altitude_ft > 0 ? fms[m].altitude_ft : curAlt)
                        var isAct = (m === 0)

                        ctx.fillStyle = isAct ? "#FF33FF" : "#FFFFFF"
                        ctx.beginPath()
                        ctx.moveTo(mx, my - 5)
                        ctx.lineTo(mx + 2, my - 2)
                        ctx.lineTo(mx + 5, my)
                        ctx.lineTo(mx + 2, my + 2)
                        ctx.lineTo(mx, my + 5)
                        ctx.lineTo(mx - 2, my + 2)
                        ctx.lineTo(mx - 5, my)
                        ctx.lineTo(mx - 2, my - 2)
                        ctx.closePath()
                        ctx.fill()

                        if (fms[m].id !== "") {
                            ctx.fillStyle = isAct ? "#FF66FF" : "#FFFFFF"
                            ctx.fillText(fms[m].id, mx, my - 8)
                        }
                    }
                    ctx.restore()
                }

                // 10. Вектор фактического пути (зелёный при |V/S| > 300 fpm и скорости > 60 kts)
                var acX = plotX + 4 * sx
                var acY = drumAcY
                var noseX = acX + 38 * sx
                var noseY = acY

                if (showAc && gsKts > 60.0 && Math.abs(vsFpm) > 300.0) {
                    var fpaRad = Math.atan2(vsFpm * 60.0, gsKts * 6076.12)
                    var vLen = 64 * sc
                    ctx.strokeStyle = "#00FF41"
                    ctx.lineWidth = 2.0
                    ctx.beginPath()
                    ctx.moveTo(noseX, noseY)
                    ctx.lineTo(noseX + Math.cos(fpaRad) * vLen, noseY - Math.sin(fpaRad) * vLen)
                    ctx.stroke()
                }
            }

            // 11. Белые образующие оси Y и X
            ctx.strokeStyle = "#FFFFFF"
            ctx.lineWidth = Math.max(1.1, 1.4 * sc)
            ctx.beginPath()
            ctx.moveTo(plotX, 0)
            ctx.lineTo(plotX, h - 2)
            ctx.moveTo(plotX, plotY + plotH)
            ctx.lineTo(plotX + plotW, plotY + plotH)
            ctx.stroke()

            // 12. Нижняя шкала дистанции (Xmin, Xquarter, Xcenter, Xmax)
            var xMarks = [0, rangeNm * 0.25, rangeNm * 0.5, rangeNm]
            ctx.fillStyle = "#FFFFFF"
            ctx.font = "bold " + Math.round(14 * sc) + "px Arial"
            ctx.textBaseline = "middle"

            for (var k = 0; k < xMarks.length; k++) {
                var valNm = xMarks[k]
                var xPos = xFromNm(valNm)
                var label = (Math.abs(valNm - Math.round(valNm)) < 0.05) ? Math.round(valNm).toString() : valNm.toFixed(1)

                if (k === 0) {
                    ctx.textAlign = "left"
                    ctx.fillText(label, xPos + 20 * sx, plotY + plotH + frameBottom / 2 + 1)
                } else if (k === xMarks.length - 1) {
                    ctx.textAlign = "right"
                    ctx.fillText(label, xPos - 4 * sx, plotY + plotH + frameBottom / 2 + 1)
                    ctx.beginPath()
                    ctx.moveTo(xPos, plotY + plotH + 2)
                    ctx.lineTo(xPos, h - 2)
                    ctx.stroke()
                } else {
                    ctx.textAlign = "center"
                    ctx.fillText(label, xPos, plotY + plotH + frameBottom / 2 + 1)
                }
            }

            // 13. Чёрный барабан текущей высоты с белой рамкой, указателем вправо и силуэт Falcon 7X
            if (!isBlank && showAc) {
                var drumW = Math.round(78 * sx)
                var ptrW = Math.round(7 * sx)
                var drumX = plotX - ptrW - drumW
                var drumY = Math.round(drumAcY - drumH / 2)

                // Корпус барабана с треугольным носиком вправо к оси Y (строго по FIGURE 02-34_1-28-08)
                ctx.fillStyle = "#000000"
                ctx.strokeStyle = "#E0E0E0"
                ctx.lineWidth = 1.1
                ctx.beginPath()
                ctx.moveTo(drumX, drumY)
                ctx.lineTo(drumX + drumW, drumY)
                ctx.lineTo(drumX + drumW, drumAcY - 5 * sy)
                ctx.lineTo(plotX - 1, drumAcY)
                ctx.lineTo(drumX + drumW, drumAcY + 5 * sy)
                ctx.lineTo(drumX + drumW, drumY + drumH)
                ctx.lineTo(drumX, drumY + drumH)
                ctx.closePath()
                ctx.fill()
                ctx.stroke()

                // Округление до 20 ft для аутентичного барабана EASy (00 / 20 / 40 / 60 / 80)
                var drumAlt = Math.max(0, Math.round(curAlt / 20.0) * 20)
                var tensUp = (drumAlt + 20) % 100
                var tensDn = (drumAlt + 80) % 100

                ctx.save()
                ctx.beginPath()
                ctx.rect(drumX + 1, drumY + 1, drumW - 2, drumH - 2)
                ctx.clip()

                ctx.fillStyle = "#68B82E"
                ctx.font = "bold " + Math.round(10 * sc) + "px Arial"
                ctx.textAlign = "right"
                ctx.textBaseline = "middle"
                ctx.fillText(("00" + tensUp).slice(-2), drumX + drumW - 5 * sx, drumY + 6 * sy)
                ctx.fillText(("00" + tensDn).slice(-2), drumX + drumW - 5 * sx, drumY + drumH - 6 * sy)

                drawEasyAltText(drumAlt, drumX + drumW - 5 * sx, drumAcY + 0.5, 20 * sc, 12.5 * sc, "#78D636", false)
                ctx.restore()

                // Белый силуэт самолёта Falcon 7X
                var planeX = plotX + 4 * sx
                ctx.save()
                ctx.fillStyle = "#FFFFFF"
                ctx.beginPath()
                ctx.moveTo(planeX + 38 * sx, drumAcY + 1 * sy)
                ctx.lineTo(planeX + 30 * sx, drumAcY - 2 * sy)
                ctx.lineTo(planeX + 15 * sx, drumAcY - 2 * sy)
                ctx.lineTo(planeX + 10 * sx, drumAcY - 3.5 * sy)
                ctx.lineTo(planeX + 6 * sx, drumAcY - 3.5 * sy)
                ctx.lineTo(planeX + 1 * sx, drumAcY - 10 * sy)
                ctx.lineTo(planeX - 2 * sx, drumAcY - 10 * sy)
                ctx.lineTo(planeX + 2 * sx, drumAcY - 2 * sy)
                ctx.lineTo(planeX, drumAcY + 1 * sy)
                ctx.lineTo(planeX + 5 * sx, drumAcY + 2 * sy)
                ctx.lineTo(planeX + 32 * sx, drumAcY + 2 * sy)
                ctx.closePath()
                ctx.fill()
                ctx.restore()
            }

            // 14. ОБЪЁМНАЯ 3D-КНОПКА РЕЖИМА [◁ / A T R K] В ПРАВОЙ КОЛОНКЕ
            var btnX = plotX + plotW + Math.round(10 * sx)
            var btnY = Math.round(8 * sy)
            var btnW = Math.round(42 * sx)
            var btnH = Math.round(124 * sy)
            var bevel = Math.max(2, Math.round(2.5 * sc))

            ctx.fillStyle = "#4A4A4A"
            ctx.fillRect(btnX - 1, btnY - 1, btnW + 2, btnH + 2)

            ctx.fillStyle = "#8C8C8C"
            ctx.fillRect(btnX, btnY, btnW, btnH)

            ctx.fillStyle = root.modeMenuOpen ? "#454545" : "#D4D4D4"
            ctx.beginPath()
            ctx.moveTo(btnX, btnY)
            ctx.lineTo(btnX + btnW, btnY)
            ctx.lineTo(btnX + btnW - bevel, btnY + bevel)
            ctx.lineTo(btnX + bevel, btnY + bevel)
            ctx.lineTo(btnX + bevel, btnY + btnH - bevel)
            ctx.lineTo(btnX, btnY + btnH)
            ctx.closePath()
            ctx.fill()

            ctx.fillStyle = root.modeMenuOpen ? "#D4D4D4" : "#3E3E3E"
            ctx.beginPath()
            ctx.moveTo(btnX + btnW, btnY + btnH)
            ctx.lineTo(btnX, btnY + btnH)
            ctx.lineTo(btnX + bevel, btnY + btnH - bevel)
            ctx.lineTo(btnX + btnW - bevel, btnY + btnH - bevel)
            ctx.lineTo(btnX + btnW - bevel, btnY + bevel)
            ctx.lineTo(btnX + btnW, btnY)
            ctx.closePath()
            ctx.fill()

            if (root.modeMenuOpen) {
                ctx.strokeStyle = "#00B8FF"
                ctx.lineWidth = Math.max(1.5, 2.0 * sc)
                ctx.strokeRect(btnX - 3 * sx, btnY - 3 * sy, btnW + 6 * sx, btnH + 6 * sy)
            }

            var triCx = btnX + btnW / 2
            var triCy = btnY + Math.round(17 * sy)
            ctx.fillStyle = "#000000"
            ctx.strokeStyle = "#FFFFFF"
            ctx.lineWidth = Math.max(1.1, 1.4 * sc)
            ctx.beginPath()
            ctx.moveTo(triCx - 6 * sx, triCy)
            ctx.lineTo(triCx + 5 * sx, triCy - 5.5 * sy)
            ctx.lineTo(triCx + 5 * sx, triCy + 5.5 * sy)
            ctx.closePath()
            ctx.fill()
            ctx.stroke()

            var letters = []
            if (effMode === "ATRK") letters = ["A", "T", "R", "K"]
            else if (effMode === "AFPL") letters = ["A", "F", "P", "L"]
            else if (effMode === "TRK") letters = ["T", "R", "K"]
            else letters = ["F", "P", "L"]

            var boxPadX = Math.round(9 * sx)
            var innerX = btnX + boxPadX
            var innerY = btnY + Math.round(31 * sy)
            var innerW = btnW - boxPadX * 2
            var innerH = Math.round(19 * sy) * letters.length + Math.round(6 * sy)

            ctx.fillStyle = "#000000"
            ctx.fillRect(innerX, innerY, innerW, innerH)
            ctx.strokeStyle = "#FFFFFF"
            ctx.lineWidth = 1.1
            ctx.strokeRect(innerX, innerY, innerW, innerH)

            if (effMode === "ATRK" || effMode === "AFPL") {
                var sepY = innerY + Math.round(21 * sy) + 0.5
                ctx.beginPath()
                ctx.moveTo(innerX, sepY)
                ctx.lineTo(innerX + innerW, sepY)
                ctx.stroke()
            }

            ctx.fillStyle = "#FFFFFF"
            ctx.font = "bold " + Math.round(14 * sc) + "px Arial"
            ctx.textAlign = "center"
            ctx.textBaseline = "middle"

            for (var li = 0; li < letters.length; li++) {
                var ly = innerY + Math.round(12 * sy) + li * Math.round(19 * sy)
                ctx.fillText(letters[li], innerX + innerW / 2, ly)
            }

            var fpaDeg = (gsKts > 10.0)
                         ? Math.abs(Math.atan2(vsFpm * 60.0, gsKts * 6076.12) * 180.0 / Math.PI)
                         : 0.0
            ctx.fillStyle = "#E8E8E8"
            ctx.font = "bold " + Math.round(11 * sc) + "px Arial"
            ctx.textAlign = "center"
            ctx.fillText(fpaDeg.toFixed(1) + "°", plotX + plotW + frameRight / 2, plotY + plotH - Math.round(6 * sy))
            ctx.fillText(rangeNm.toFixed(0), plotX + plotW + frameRight / 2, plotY + plotH + frameBottom / 2 + 1)

            // 15. Выпадающее меню выбора режима с 3D-фасками каждой кнопки
            if (root.modeMenuOpen) {
                var menuW = Math.round(196 * sx)
                var menuH = Math.round(96 * sy)
                var menuX = btnX - menuW - Math.round(4 * sx)
                var menuY = btnY + Math.round(2 * sy)
                var rowH = menuH / 3.0
                var mBevel = Math.max(2, Math.round(2.2 * sc))

                ctx.fillStyle = "#3A3A3A"
                ctx.fillRect(menuX - 1, menuY - 1, menuW + 2, menuH + 2)

                var items = [
                    {key: "AUTO", label: "Auto Select"},
                    {key: "TRK",  label: "Manual Select TRK"},
                    {key: "FPL",  label: "Manual Select FPL"}
                ]

                ctx.font = "bold " + Math.round(14 * sc) + "px Arial"
                ctx.textAlign = "center"
                ctx.textBaseline = "middle"

                for (var mi = 0; mi < items.length; mi++) {
                    var ry = Math.round(menuY + mi * rowH)
                    var rh = Math.round(rowH)

                    ctx.fillStyle = "#828282"
                    ctx.fillRect(menuX, ry, menuW, rh)

                    ctx.fillStyle = "#D4D4D4"
                    ctx.beginPath()
                    ctx.moveTo(menuX, ry)
                    ctx.lineTo(menuX + menuW, ry)
                    ctx.lineTo(menuX + menuW - mBevel, ry + mBevel)
                    ctx.lineTo(menuX + mBevel, ry + mBevel)
                    ctx.lineTo(menuX + mBevel, ry + rh - mBevel)
                    ctx.lineTo(menuX, ry + rh)
                    ctx.closePath()
                    ctx.fill()

                    ctx.fillStyle = "#424242"
                    ctx.beginPath()
                    ctx.moveTo(menuX + menuW, ry + rh)
                    ctx.lineTo(menuX, ry + rh)
                    ctx.lineTo(menuX + mBevel, ry + rh - mBevel)
                    ctx.lineTo(menuX + menuW - mBevel, ry + rh - mBevel)
                    ctx.lineTo(menuX + menuW - mBevel, ry + mBevel)
                    ctx.lineTo(menuX + menuW, ry)
                    ctx.closePath()
                    ctx.fill()

                    ctx.fillStyle = (selMode === items[mi].key) ? "#6CE02B" : "#FFFFFF"
                    ctx.fillText(items[mi].label, menuX + menuW / 2, ry + rh / 2 + 1)
                }
            }
        }
    }
}
