package com.honestdamage.screener.screening

import com.honestdamage.screener.model.RulerCalibration
import java.math.BigDecimal
import java.math.RoundingMode
import kotlin.math.hypot

/**
 * Калибровка пиксель → м² по отметке масштабной линейки на снимке.
 *
 * Приложение 1 к п. 46 требует узловые снимки с вертикальной линейкой вплотную к детали:
 * именно линейка превращает маску CV в кв. м, а с ней — в нормо-час приложения 3. Здесь
 * ровно одно действие: длина линейки в сантиметрах делится на её длину в пикселях кадра.
 * Никаких «средних см на пиксель по классу снимка» — калибровка либо есть, либо её нет.
 */
sealed interface RulerReading {
    /** см на один пиксель кадра CV; `rulerPxInFrame` — длина линейки в тех же пикселях. */
    data class Calibrated(val cmPerFramePx: Double, val rulerPxInFrame: Double) : RulerReading

    /** Линейка отмечена, но применить её нельзя: причина обязана попасть в finding. */
    data class Unusable(val reason: String) : RulerReading
}

object RulerArea {
    /**
     * Минимальная длина линейки в пикселях кадра. Ниже неё `см/px` берётся по нескольким
     * пикселям: площадь маски становится функцией одного неверного клика, а не измерения.
     */
    const val MIN_RULER_PX = 20.0

    /**
     * `frameWidthPx`/`frameHeightPx` — кадр, в котором CV-сервис измерил маску
     * (`image.width`/`image.height` ответа сервиса: исходный кадр, не letterbox-поле).
     * Расхождение с размерами снимка, на котором отмечены концы, означает другой снимок
     * или поворот по EXIF, которого cv2 не применяет: калибровка снимается, а не
     * «приводится» коэффициентами.
     */
    fun readingOf(ruler: RulerCalibration?, frameWidthPx: Int, frameHeightPx: Int): RulerReading? {
        if (ruler == null) return null
        if (frameWidthPx <= 0 || frameHeightPx <= 0) {
            return RulerReading.Unusable("CV-сервис не отдал размеры кадра")
        }
        if (frameWidthPx != ruler.imageWidthPx || frameHeightPx != ruler.imageHeightPx) {
            return RulerReading.Unusable(
                "размеры кадра CV ${frameWidthPx}×${frameHeightPx} px не совпадают с размерами снимка " +
                    "${ruler.imageWidthPx}×${ruler.imageHeightPx} px, на котором отмечена линейка: " +
                    "калибровка относится к другому снимку или к повёрнутому EXIF-кадру",
            )
        }
        val rulerPx = spanPx(ruler)
        if (rulerPx < MIN_RULER_PX) {
            return RulerReading.Unusable(
                "отмечено только ${rulerPx.toInt()} px линейки — меньше ${MIN_RULER_PX.toInt()} px, " +
                    "по такому отрезку см на пиксель не вычисляется",
            )
        }
        return RulerReading.Calibrated(cmPerFramePx = ruler.lengthCm / rulerPx, rulerPxInFrame = rulerPx)
    }

    /**
     * Площадь маски в кв. м. Значение округляется до 4 знаков: узлы таблицы приложения 3
     * идут с шагом 0,01, и лишний разряд здесь ничего не решает, а вот двоичное значение
     * `BigDecimal(Double)` сдвигает границу 0,30.
     */
    fun areaSqm(reading: RulerReading?, areaFramePx: Long): BigDecimal? {
        val calibrated = reading as? RulerReading.Calibrated ?: return null
        if (areaFramePx <= 0) return null
        val squareCm = areaFramePx * calibrated.cmPerFramePx * calibrated.cmPerFramePx
        // `toString()` обязателен: BigDecimal(Double) берёт двоичное значение двоичного
        // числа и 0,30 превращает в 0.2999999999999999944, что сдвигает границу таблицы.
        return BigDecimal((squareCm / 10_000.0).toString()).setScale(4, RoundingMode.HALF_UP)
    }

    /** Расстояние между концами линейки в пикселях снимка. */
    fun spanPx(ruler: RulerCalibration): Double =
        hypot(ruler.toX - ruler.fromX, ruler.toY - ruler.fromY)
}
