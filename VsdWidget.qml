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

            // 1. Образующий серый фон EASy (#7B7B7B) без верхней перемычки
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

            // 2. Чёрное поле графика от самого верхнего края окна
            ctx.fillStyle = "#000000"
            ctx.fillRect(plotX, plotY, plotW, plotH)

            // Левая голубая кромка окна
            ctx.fillStyle = "#0099FF"
            ctx.fillRect(0, 0, Math.max(2, Math.round(3 * sx)), h)

            // Белая вертикальная разделительная линия между графиком и правой серой панелью
            ctx.strokeStyle = "#E6E6E6"
            ctx.lineWidth = Math.max(1.0, 1.4 * sc)
            ctx.beginPath()
            ctx.moveTo(plotX + plotW + 0.5, 0)
            ctx.lineTo(plotX + plotW + 0.5, h)
            ctx.stroke()

            // 3. Чтение данных из контроллера (с эталонным фолбэком при отключенном X-Plane)
            var hasCtrl = (typeof vsdController !== "undefined" && vsdController !== null && vsdController.connected)
            var rangeNm = hasCtrl ? Math.max(1.0, vsdController.rangeNm) : 22.0
            var curAlt = hasCtrl ? vsdController.currentAltFt : 5500.0
            var selAlt = hasCtrl ? vsdController.selectedAltFt : 5500.0
            var vsFpm = hasCtrl ? vsdController.verticalSpeedFpm : 0.0
            var gsKts = hasCtrl ? Math.max(60.0, vsdController.groundSpeedKts) : 240.0
            var fms = hasCtrl ? vsdController.fmsProfile : []

            var selMode = hasCtrl ? vsdController.selectedMode : root.demoMode
            var effMode = hasCtrl
                          ? vsdController.effectiveMode
                          : (root.demoMode === "AUTO" ? "ATRK" : root.demoMode)
            var showAc = hasCtrl ? vsdController.showAirplane : (root.demoMode !== "FPL")
            var isBlank = hasCtrl ? vsdController.blankDisplay : false

            var terrain = hasCtrl ? vsdController.terrainPoints : [
                {dist_nm: 0.0, elevation_ft: 950, valid: true},
                {dist_nm: 3.0, elevation_ft: 980, valid: true},
                {dist_nm: 6.0, elevation_ft: 1020, valid: true},
                {dist_nm: 7.5, elevation_ft: 1050, valid: true},
                {dist_nm: 8.3, elevation_ft: 1680, valid: true},
                {dist_nm: 9.0, elevation_ft: 1150, valid: true},
                {dist_nm: 10.0, elevation_ft: 1320, valid: true},
                {dist_nm: 10.6, elevation_ft: 1480, valid: true},
                {dist_nm: 11.2, elevation_ft: 1100, valid: true},
                {dist_nm: 13.5, elevation_ft: 1150, valid: true},
                {dist_nm: 15.5, elevation_ft: 1100, valid: true},
                {dist_nm: 16.3, elevation_ft: 1380, valid: true},
                {dist_nm: 17.5, elevation_ft: 1200, valid: true},
                {dist_nm: 18.8, elevation_ft: 1350, valid: true},
                {dist_nm: 20.0, elevation_ft: 1880, valid: true},
                {dist_nm: 21.1, elevation_ft: 2620, valid: true},
                {dist_nm: 21.5, elevation_ft: 2450, valid: true},
                {dist_nm: 22.0, elevation_ft: 3050, valid: true}
            ]

            // 4. Скользящая шкала высот (CODDE 1 FIGURE 02-34_1-28-06)
            var altStep = 3000.0
            var altSpan = 10200.0
            var minAlt = 0.0
            var maxAlt = altSpan

            if (curAlt > 7500.0) {
                minAlt = Math.max(0.0, curAlt - altSpan * 0.55)
                maxAlt = minAlt + altSpan
            }

            function xFromNm(nm) {
                return plotX + (Math.min(rangeNm, Math.max(0, nm)) / rangeNm) * plotW
            }

            function yFromAlt(alt) {
                var ratio = (alt - minAlt) / Math.max(1, (maxAlt - minAlt))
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

            // 5. Тонкие вертикальные линии сетки дистанции (Xquarter, Xcenter) внутри графика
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

            // 6. Левая шкала высот (засечки и 3–4 скользящие подписи с шагом 3000 ft)
            var subStep = altStep / 2.0
            var firstTick = Math.floor(minAlt / subStep) * subStep
            var scaleBigPx = 22 * sc
            var scaleSmallPx = 14 * sc

            ctx.save()
            ctx.beginPath()
            ctx.rect(0, plotY, plotX + 2, plotH + 4)
            ctx.clip()

            for (var a = firstTick; a <= maxAlt + subStep; a += subStep) {
                if (a < 0) continue
                var yTick = Math.round(yFromAlt(a)) + 0.5
                if (yTick < plotY + 2 || yTick > plotY + plotH + 2) continue

                var isMajor = (Math.round(a) % altStep === 0)
                ctx.strokeStyle = "#FFFFFF"
                ctx.lineWidth = Math.max(1.1, 1.4 * sc)
                ctx.beginPath()
                ctx.moveTo(plotX - (isMajor ? 7 * sx : 4 * sx), yTick)
                ctx.lineTo(plotX, yTick)
                ctx.stroke()

                if (isMajor) {
                    drawEasyAltText(a, plotX - 20 * sx, yTick, scaleBigPx, scaleSmallPx, "#FFFFFF", true)
                }
            }
            ctx.restore()

            if (!isBlank) {
                // 7. Полигон рельефа с E-GPWS цветовой индикацией (FIGURE 02-34_1-28-08)
                if (terrain.length > 1) {
                    var baseY = plotY + plotH
                    ctx.save()
                    ctx.beginPath()
                    ctx.rect(plotX, plotY, plotW, plotH)
                    ctx.clip()

                    for (var t = 0; t < terrain.length - 1; t++) {
                        var p1 = terrain[t]
                        var p2 = terrain[t + 1]
                        if (!p1.valid || !p2.valid) continue

                        var x1 = xFromNm(p1.dist_nm)
                        var x2 = xFromNm(p2.dist_nm)
                        var y1 = yFromAlt(p1.elevation_ft)
                        var y2 = yFromAlt(p2.elevation_ft)
                        var maxSegElev = Math.max(p1.elevation_ft, p2.elevation_ft)
                        var clearance = curAlt - maxSegElev

                        var segColor = "#938F26"
                        if (showAc && curAlt > 500) {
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

                    // Нижняя штриховка на участках без данных (valid === false)
                    ctx.strokeStyle = "#938F26"
                    ctx.lineWidth = 1.4
                    for (var u = 0; u < terrain.length - 1; u++) {
                        if (!terrain[u].valid || !terrain[u + 1].valid) {
                            var gx1 = xFromNm(terrain[u].dist_nm)
                            var gx2 = xFromNm(terrain[u + 1].dist_nm)
                            for (var hx = gx1; hx < gx2; hx += 6) {
                                ctx.beginPath()
                                ctx.moveTo(hx, baseY)
                                ctx.lineTo(hx + 4, baseY - 5)
                                ctx.stroke()
                            }
                        }
                    }
                    ctx.restore()
                }

                // 8. Заданная высота ASEL (пунктир + рамка справа с парковкой)
                var rawYSel = yFromAlt(selAlt)
                var ySel = Math.min(plotY + plotH - 2, Math.max(plotY + 2, rawYSel))

                ctx.save()
                ctx.strokeStyle = "#FF66FF"
                ctx.lineWidth = Math.max(2.2, 3.2 * sc)
                ctx.setLineDash([Math.round(7 * sx), Math.round(7 * sx)])
                ctx.beginPath()
                ctx.moveTo(plotX + (showAc ? 30 * sx : 0), ySel)
                ctx.lineTo(plotX + plotW, ySel)
                ctx.stroke()
                ctx.restore()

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
                        var prevX = (f === 0) ? xFromNm(0) : xFromNm(fms[f - 1].dist_nm)
                        var prevY = (f === 0) ? yFromAlt(curAlt) : yFromAlt(fms[f - 1].altitude_ft > 0 ? fms[f - 1].altitude_ft : curAlt)
                        var fx = xFromNm(fms[f].dist_nm)
                        var fy = yFromAlt(fms[f].altitude_ft > 0 ? fms[f].altitude_ft : curAlt)

                        ctx.strokeStyle = (f === 0) ? "#FF33FF" : "#FFFFFF"
                        ctx.lineWidth = 1.8
                        ctx.beginPath()
                        ctx.moveTo(prevX, prevY)
                        ctx.lineTo(fx, fy)
                        ctx.stroke()
                    }

                    ctx.font = "bold " + Math.round(10 * sc) + "px Arial"
                    ctx.textAlign = "center"
                    ctx.textBaseline = "bottom"

                    for (var m = 0; m < fms.length; m++) {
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

                // 10. Вектор фактического пути (зелёный при |V/S| > 300 fpm)
                var acX = plotX + 4 * sx
                var acY = Math.min(plotY + plotH - 10 * sy, Math.max(plotY + 10 * sy, yFromAlt(curAlt)))
                var noseX = acX + 38 * sx
                var noseY = acY

                if (showAc && Math.abs(vsFpm) > 300.0) {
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

            // 12. Нижняя шкала дистанции (0, Xquarter, Xcenter, Xmax)
            var xMarks = [0, rangeNm * 0.25, rangeNm * 0.5, rangeNm]
            ctx.fillStyle = "#FFFFFF"
            ctx.font = "bold " + Math.round(14 * sc) + "px Arial"
            ctx.textBaseline = "middle"

            for (var k = 0; k < xMarks.length; k++) {
                var valNm = xMarks[k]
                var xPos = xFromNm(valNm)
                var label = (valNm % 1 === 0) ? valNm.toFixed(0) : valNm.toFixed(1)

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

            // 13. Барабан текущей высоты слева, малиновый флажок и силуэт Falcon 7X
            if (!isBlank && showAc) {
                var drumAcY = Math.min(plotY + plotH - 10 * sy, Math.max(plotY + 10 * sy, yFromAlt(curAlt)))

                ctx.fillStyle = "#FF66FF"
                ctx.beginPath()
                ctx.moveTo(plotX, drumAcY - 11 * sy)
                ctx.lineTo(plotX - 9 * sx, drumAcY - 11 * sy)
                ctx.lineTo(plotX - 15 * sx, drumAcY)
                ctx.lineTo(plotX - 9 * sx, drumAcY + 11 * sy)
                ctx.lineTo(plotX, drumAcY + 11 * sy)
                ctx.closePath()
                ctx.fill()

                var drumW = Math.round(78 * sx)
                var drumH = Math.round(35 * sy)
                var drumX = plotX - Math.round(10 * sx) - drumW
                var drumY = drumAcY - drumH / 2

                ctx.fillStyle = "#000000"
                ctx.fillRect(drumX, drumY, drumW, drumH)

                ctx.save()
                ctx.beginPath()
                ctx.rect(drumX, drumY, drumW, drumH)
                ctx.clip()

                var tensUp = (Math.round(curAlt) + 20) % 100
                var tensDn = (Math.round(curAlt) + 80) % 100
                ctx.fillStyle = "#68B82E"
                ctx.font = "bold " + Math.round(11 * sc) + "px Arial"
                ctx.textAlign = "right"
                ctx.textBaseline = "middle"
                ctx.fillText(("00" + tensUp).slice(-2), drumX + drumW - 5 * sx, drumY + 5 * sy)
                ctx.fillText(("00" + tensDn).slice(-2), drumX + drumW - 5 * sx, drumY + drumH - 4 * sy)

                drawEasyAltText(curAlt, drumX + drumW - 5 * sx, drumAcY + 1, 21 * sc, 13 * sc, "#78D636", false)
                ctx.restore()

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

            // Верхний и левый блик фаски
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

            // Нижняя и правая тень фаски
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

            // Треугольник-стрелка влево ◁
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

            // Чёрная внутренняя табличка режима (A T R K / A F P L / T R K / F P L)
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

            // Нижний цифровой индикатор в правой серой колонке (FPA° и дальность)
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

                    // Верхняя и левая светлая фаска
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

                    // Нижняя и правая тёмная тень фаски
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
