package fr.hackathon54.agent

import android.app.Activity
import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.Drawable
import android.graphics.drawable.LayerDrawable
import android.graphics.drawable.StateListDrawable
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.WindowInsetsController
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView

object Palette {
    val BACKGROUND = Color.parseColor("#F2F3F3")
    val PRESSED = Color.parseColor("#E4E6E6")
    val INK = Color.parseColor("#15181A")
    val MUTED = Color.parseColor("#6A7074")
    val HAIRLINE = Color.parseColor("#C9CDCD")
    val ACCENT = Color.parseColor("#3E5641")
    val ALERT = Color.parseColor("#C42E1B")
}

class Sobre(private val context: Context) {
    private val density = context.resources.displayMetrics.density

    fun dp(value: Int): Int = (value * density).toInt()

    fun applyWindow(activity: Activity) {
        activity.window.decorView.setBackgroundColor(Palette.BACKGROUND)
        @Suppress("DEPRECATION")
        activity.window.statusBarColor = Palette.BACKGROUND
        @Suppress("DEPRECATION")
        activity.window.navigationBarColor = Palette.BACKGROUND
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R) {
            activity.window.insetsController?.setSystemBarsAppearance(
                WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS,
                WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS,
            )
        } else {
            @Suppress("DEPRECATION")
            activity.window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
        }
    }

    fun title(text: String) = label(text, 12f, Palette.INK).apply {
        typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        letterSpacing = 0.18f
        setPadding(0, dp(16), 0, dp(4))
    }

    fun section(text: String) = label(text.uppercase(), 11f, Palette.MUTED).apply {
        letterSpacing = 0.14f
        setPadding(0, dp(20), 0, dp(6))
    }

    fun body(text: String = "") = label(text, 14f, Palette.INK)

    fun note(text: String = "") = label(text, 12f, Palette.MUTED)

    fun figures(text: String = "", sizeSp: Float = 12f) = label(text, sizeSp, Palette.INK).apply {
        typeface = Typeface.MONOSPACE
    }

    fun action(text: String, onTap: () -> Unit) = label(text.uppercase(), 13f, Palette.ACCENT).apply {
        typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        letterSpacing = 0.08f
        gravity = Gravity.CENTER_VERTICAL
        minHeight = dp(48)
        setPadding(dp(2), 0, dp(12), 0)
        background = actionBackground()
        isClickable = true
        isFocusable = true
        setOnClickListener { onTap() }
    }

    fun actionRow(vararg actions: TextView) = LinearLayout(context).apply {
        orientation = LinearLayout.HORIZONTAL
        actions.forEachIndexed { index, action ->
            val params = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            if (index > 0) params.marginStart = dp(12)
            addView(action, params)
        }
    }

    fun field(hintText: String, type: Int = InputType.TYPE_CLASS_TEXT) = EditText(context).apply {
        hint = hintText
        inputType = type
        isSingleLine = true
        textSize = 15f
        setTextColor(Palette.INK)
        setHintTextColor(Palette.MUTED)
        backgroundTintList = null
        background = underline(Palette.HAIRLINE, Color.TRANSPARENT)
        minHeight = dp(48)
        setPadding(0, dp(8), 0, dp(8))
    }

    fun hairline() = View(context).apply {
        setBackgroundColor(Palette.HAIRLINE)
        layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 1)
    }

    fun selectableRow(): LinearLayout = LinearLayout(context).apply {
        orientation = LinearLayout.VERTICAL
        minimumHeight = dp(48)
        gravity = Gravity.CENTER_VERTICAL
        setPadding(dp(12), dp(8), dp(8), dp(8))
        isClickable = true
        isFocusable = true
    }

    fun markSelected(row: View, isSelected: Boolean) {
        row.background = if (isSelected) selectedBackground() else pressedOnly()
    }

    private fun label(text: String, sizeSp: Float, color: Int) = TextView(context).apply {
        this.text = text
        setTextSize(TypedValue.COMPLEX_UNIT_SP, sizeSp)
        setTextColor(color)
        typeface = Typeface.SANS_SERIF
        includeFontPadding = false
    }

    private fun actionBackground(): Drawable = StateListDrawable().apply {
        addState(intArrayOf(android.R.attr.state_pressed), underline(Palette.ACCENT, Palette.PRESSED))
        addState(intArrayOf(), underline(Palette.ACCENT, Color.TRANSPARENT))
    }

    private fun pressedOnly(): Drawable = StateListDrawable().apply {
        addState(intArrayOf(android.R.attr.state_pressed), ColorDrawable(Palette.PRESSED))
        addState(intArrayOf(), ColorDrawable(Color.TRANSPARENT))
    }

    private fun selectedBackground(): Drawable {
        val marker = LayerDrawable(arrayOf(ColorDrawable(Color.TRANSPARENT), ColorDrawable(Palette.ACCENT)))
        marker.setLayerGravity(1, Gravity.START or Gravity.FILL_VERTICAL)
        marker.setLayerWidth(1, dp(3))
        return StateListDrawable().apply {
            addState(intArrayOf(android.R.attr.state_pressed), ColorDrawable(Palette.PRESSED))
            addState(intArrayOf(), marker)
        }
    }

    private fun underline(lineColor: Int, fillColor: Int): Drawable {
        val layers = LayerDrawable(arrayOf(ColorDrawable(fillColor), ColorDrawable(lineColor)))
        layers.setLayerGravity(1, Gravity.BOTTOM or Gravity.FILL_HORIZONTAL)
        layers.setLayerHeight(1, dp(1).coerceAtLeast(1))
        return layers
    }
}
