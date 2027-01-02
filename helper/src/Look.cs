using System.Drawing.Drawing2D;
using System.Runtime.InteropServices;

namespace Phosphor;

/// <summary>和 Surface 上的 Phosphor 同一組顏色（style.css）與圓角元件。</summary>
internal static class Look
{
    public static readonly Color Ground = Hex(0x101418), Panel = Hex(0x181e25), Control = Hex(0x262e37), Press = Hex(0x35414d), Line = Hex(0x2b343e),
        Ink = Hex(0xe8ecf0), Dim = Hex(0x9aa7b4), Faint = Hex(0x6b7885), Accent = Hex(0x2f6fde), Danger = Hex(0x8c2f39), Good = Hex(0x4cc38a);
    public const string Face = "Microsoft JhengHei UI";
    private static Color Hex(int v) => Color.FromArgb(255, v >> 16, v >> 8 & 255, v & 255);

    public static GraphicsPath Round(RectangleF r, float radius)
    {
        var p = new GraphicsPath();
        var d = Math.Min(radius * 2, Math.Min(r.Width, r.Height));
        p.AddArc(r.X, r.Y, d, d, 180, 90);
        p.AddArc(r.Right - d, r.Y, d, d, 270, 90);
        p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
        p.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
        p.CloseFigure();
        return p;
    }

    public static void Fill(Graphics g, RectangleF r, float radius, Color color)
    {
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.PixelOffsetMode = PixelOffsetMode.HighQuality;
        using var p = Round(r, radius);
        using var b = new SolidBrush(color);
        g.FillPath(b, p);
    }

    /// <summary>用鍵盤操作時才畫的外框。</summary>
    public static void Focus(Graphics g, Control c, float radius)
    {
        using var p = Round(new(1.5f, 1.5f, c.Width - 3, c.Height - 3), radius);
        using var pen = new Pen(Ink, 2);
        g.DrawPath(pen, p);
    }

    /// <summary>深色的標題列和圓角，舊版 Windows 沒有就略過。</summary>
    public static void Dress(nint window, bool menu = false)
    {
        int dark = 1, round = 2;
        _ = DwmSetWindowAttribute(window, 20, ref dark, 4);
        if (menu) _ = DwmSetWindowAttribute(window, 33, ref round, 4);
    }

    [DllImport("dwmapi.dll")] private static extern int DwmSetWindowAttribute(nint window, int what, ref int value, int size);
}

/// <summary>圓角按鈕。</summary>
internal sealed class Pill : Button
{
    private readonly Color back;
    private bool over, down;

    public Pill(string text, Color back, Color ink, Action act)
    {
        SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
        (Text, this.back, ForeColor, Cursor) = (text, back, ink, Cursors.Hand);
        Click += (_, _) => BeginInvoke(act);      // 換頁會移除這個按鈕，等這次點擊處理完再做
    }

    protected override void OnMouseEnter(EventArgs e) { over = true; base.OnMouseEnter(e); Invalidate(); }
    protected override void OnMouseLeave(EventArgs e) { over = false; base.OnMouseLeave(e); Invalidate(); }
    protected override void OnMouseDown(MouseEventArgs e) { down = true; base.OnMouseDown(e); Invalidate(); }
    protected override void OnMouseUp(MouseEventArgs e) { down = false; base.OnMouseUp(e); Invalidate(); }

    protected override void OnPaint(PaintEventArgs e)
    {
        e.Graphics.Clear(Parent!.BackColor);
        var color = back == Color.Empty ? over ? Look.Line : Parent.BackColor : !Enabled ? Look.Line : down ? ControlPaint.Dark(back, 0) : over ? ControlPaint.Light(back, .15f) : back;
        Look.Fill(e.Graphics, ClientRectangle, Height / 2f, color);
        if (Focused && ShowFocusCues) Look.Focus(e.Graphics, this, Height / 2f);
        TextRenderer.DrawText(e.Graphics, Text, Font, ClientRectangle, Enabled ? ForeColor : Look.Faint, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine | TextFormatFlags.NoPrefix);
    }
}

/// <summary>一列開關：左邊是名稱和說明，右邊是滑動的圓點。</summary>
internal sealed class Toggle : CheckBox
{
    private readonly string note;
    private readonly Font small;

    public Toggle(string text, string note, bool on, Font small, Action<bool> changed)
    {
        SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
        (Text, this.note, this.small, Checked, ForeColor, Cursor, AccessibleDescription) = (text, note, small, on, Look.Ink, Cursors.Hand, note);
        CheckedChanged += (_, _) => { Invalidate(); changed(Checked); };
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics;
        g.Clear(Parent!.BackColor);
        int high = Height / 2, wide = high * 9 / 5, room = Width - wide - high / 2;
        const TextFormatFlags flags = TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine | TextFormatFlags.EndEllipsis;
        TextRenderer.DrawText(g, Text, Font, new Rectangle(0, 0, room, Height / 2), ForeColor, flags | TextFormatFlags.Bottom);
        TextRenderer.DrawText(g, note, small, new Rectangle(0, Height / 2, room, Height / 2), Look.Dim, flags | TextFormatFlags.VerticalCenter);
        var track = new RectangleF(Width - wide, (Height - high) / 2f, wide, high);
        Look.Fill(g, track, high / 2f, Checked ? Look.Accent : Look.Press);
        var gap = high * .14f;
        var knob = high - gap * 2;
        Look.Fill(g, new(Checked ? track.Right - gap - knob : track.X + gap, track.Y + gap, knob, knob), knob / 2, Checked ? Color.White : Look.Dim);
        if (Focused && ShowFocusCues) Look.Focus(g, this, 8);
    }
}

/// <summary>圓角的底板，裡面的元件直接用它的底色。</summary>
internal sealed class Plate : Panel
{
    private readonly float radius;
    public Plate(Color back, float radius)
    {
        SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.AllPaintingInWmPaint | ControlStyles.UserPaint | ControlStyles.ResizeRedraw, true);
        (BackColor, this.radius) = (back, radius);
    }
    protected override void OnPaintBackground(PaintEventArgs e) { e.Graphics.Clear(Parent!.BackColor); Look.Fill(e.Graphics, ClientRectangle, radius, BackColor); }
}

/// <summary>文字的左緣就是元件的左緣。內建的 Label 會依字級多留空白，大小字放在一起會對不齊。</summary>
internal sealed class Words : Control
{
    private readonly TextFormatFlags flags;
    public Words(string text, Font font, Color ink, bool wrap = false, bool center = false)
    {
        SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.AllPaintingInWmPaint | ControlStyles.UserPaint | ControlStyles.ResizeRedraw, true);
        (Text, Font, ForeColor, TabStop, AccessibleRole) = (text, font, ink, false, AccessibleRole.StaticText);
        flags = TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | (wrap ? TextFormatFlags.WordBreak : TextFormatFlags.SingleLine | TextFormatFlags.EndEllipsis) | (center ? TextFormatFlags.HorizontalCenter : 0);
    }
    /// <summary>這個寬度要多高。</summary>
    public int Need(int width) => TextRenderer.MeasureText(Text, Font, new(width, int.MaxValue), flags & ~TextFormatFlags.EndEllipsis).Height;
    protected override void OnTextChanged(EventArgs e) { base.OnTextChanged(e); Invalidate(); }
    protected override void OnPaint(PaintEventArgs e) { e.Graphics.Clear(Parent!.BackColor); TextRenderer.DrawText(e.Graphics, Text, Font, ClientRectangle, ForeColor, flags); }
}

/// <summary>啟動台的一格，和 Surface 上看到的一樣。只是預覽，不能按。</summary>
internal sealed class Tile : Control
{
    private readonly Image? picture;
    public Tile(string text, Image? picture, Font font)
    {
        SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.AllPaintingInWmPaint | ControlStyles.UserPaint, true);
        (Text, this.picture, Font, TabStop, AccessibleRole) = (text, picture, font, false, AccessibleRole.StaticText);
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics;
        g.Clear(Parent!.BackColor);
        Look.Fill(g, ClientRectangle, Width * .16f, Text.Length > 0 ? Look.Control : Look.Panel);
        var size = Width * .4f;
        g.InterpolationMode = InterpolationMode.HighQualityBicubic;
        if (picture is not null) g.DrawImage(picture, (Width - size) / 2, Height * .2f, size, size);
        TextRenderer.DrawText(g, Text, Font, new Rectangle(4, (int)(Height * .66f), Width - 8, (int)(Height * .26f)), Look.Ink,
            TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
    }
    protected override void Dispose(bool disposing) { if (disposing) picture?.Dispose(); base.Dispose(disposing); }
}

/// <summary>系統匣選單的深色樣式。</summary>
internal sealed class DarkMenu : ToolStripProfessionalRenderer
{
    public DarkMenu() : base(new Colors()) => RoundedEdges = false;
    protected override void OnRenderItemText(ToolStripItemTextRenderEventArgs e) { e.TextColor = e.Item.Enabled ? Look.Ink : Look.Dim; base.OnRenderItemText(e); }
    protected override void OnRenderToolStripBorder(ToolStripRenderEventArgs e) { }
    protected override void OnRenderSeparator(ToolStripSeparatorRenderEventArgs e)
    {
        using var pen = new Pen(Look.Line);
        e.Graphics.DrawLine(pen, 12, e.Item.Height / 2, e.Item.Width - 12, e.Item.Height / 2);
    }
    protected override void OnRenderMenuItemBackground(ToolStripItemRenderEventArgs e)
    {
        if (e.Item.Selected && e.Item.Enabled) Look.Fill(e.Graphics, new(4, 1, e.Item.Width - 8, e.Item.Height - 2), 8, Look.Press);
    }
    private sealed class Colors : ProfessionalColorTable
    {
        public override Color ToolStripDropDownBackground => Look.Panel;
        public override Color ImageMarginGradientBegin => Look.Panel;
        public override Color ImageMarginGradientMiddle => Look.Panel;
        public override Color ImageMarginGradientEnd => Look.Panel;
    }
}
