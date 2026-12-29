using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Shapes;
using System.Windows.Threading;

// Called exclusively on the host's WPF dispatcher. Neither layer owns the other.
public static class GrassInk
{
    static Pointer pointer;
    static Layer ink;
    static Rect monitor;
    static UIElement caption;

    class Layer : Window
    {
        const int GWL_EXSTYLE = -20, WS_EX_TRANSPARENT = 0x20, WS_EX_TOOLWINDOW = 0x80,
            WS_EX_NOACTIVATE = 0x08000000, SWP_NOACTIVATE = 0x10;
        [DllImport("user32.dll", EntryPoint="GetWindowLongW")]
        static extern int GetWindowLong(IntPtr hwnd, int index);
        [DllImport("user32.dll", EntryPoint="SetWindowLongW")]
        static extern int SetWindowLong(IntPtr hwnd, int index, int value);
        [DllImport("user32.dll", SetLastError=true)]
        static extern bool SetWindowPos(IntPtr hwnd, IntPtr after, int x, int y, int w, int h, int flags);

        internal readonly Canvas Surface = new Canvas { ClipToBounds=true };
        internal readonly Matrix FromPixels;
        readonly IntPtr hwnd;

        internal Layer()
        {
            WindowStyle = WindowStyle.None;
            ResizeMode = ResizeMode.NoResize;
            WindowStartupLocation = WindowStartupLocation.Manual;
            AllowsTransparency = true;
            Background = Brushes.Transparent;
            ShowActivated = ShowInTaskbar = Focusable = IsHitTestVisible = false;
            Topmost = true;
            Width = Height = 64;
            Content = Surface;
            // Create the layered HWND hidden: never show even one interactive frame.
            hwnd = new WindowInteropHelper(this).EnsureHandle();
            const int flags = WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE;
            SetWindowLong(hwnd, GWL_EXSTYLE, GetWindowLong(hwnd, GWL_EXSTYLE) | flags);
            if ((GetWindowLong(hwnd, GWL_EXSTYLE) & flags) != flags)
            {
                Close();
                throw new InvalidOperationException("Cannot make the overlay click-through.");
            }
            FromPixels = HwndSource.FromHwnd(hwnd).CompositionTarget.TransformFromDevice;
        }

        // The manifest is system-DPI aware. Keep the signed desktop origin in
        // physical pixels; only the local WPF content needs conversion to DIPs.
        internal void Place(int left, int top, int width, int height)
        {
            if (!IsVisible)
            {
                Width = width * FromPixels.M11;
                Height = height * FromPixels.M22;
            }
            if (!SetWindowPos(hwnd, new IntPtr(-1), left, top, width, height, SWP_NOACTIVATE))
                throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
            if (!IsVisible) Show();
        }
    }

    sealed class Pointer : Layer
    {
        readonly Stopwatch age = new Stopwatch();
        readonly DispatcherTimer timer = new DispatcherTimer { Interval=TimeSpan.FromMilliseconds(16) };
        readonly ScaleTransform pulse = new ScaleTransform();
        readonly int dx, dy;
        Point start, current, goal;

        internal Pointer()
        {
            dx = (int)Math.Round(32 / FromPixels.M11);
            dy = (int)Math.Round(32 / FromPixels.M22);
            var jade = new SolidColorBrush(Color.FromRgb(30, 231, 191));
            var outline = new SolidColorBrush(Color.FromArgb(205, 5, 54, 58));
            var ring = new Grid { Width=36, Height=36, RenderTransform=pulse,
                                  RenderTransformOrigin=new Point(.5,.5) };
            ring.Children.Add(new Ellipse { Stroke=outline, StrokeThickness=4.5,
                Fill=new SolidColorBrush(Color.FromArgb(36, 30, 231, 191)) });
            ring.Children.Add(new Ellipse { Stroke=jade, StrokeThickness=2.5, Margin=new Thickness(1) });
            Canvas.SetLeft(ring, 14);
            Canvas.SetTop(ring, 14);
            Surface.Children.Add(ring);
            var arrow = Geometry.Parse("M32,32 L53,43 44,45 49,54 44,57 39,47 33,54 Z");
            Surface.Children.Add(new Path { Data=arrow, Stroke=outline, StrokeThickness=4, StrokeLineJoin=PenLineJoin.Round });
            Surface.Children.Add(new Path { Data=arrow, Fill=jade, Stroke=Brushes.White, StrokeThickness=1.5, StrokeLineJoin=PenLineJoin.Round });
            timer.Tick += delegate {
                try { UpdatePointer(); }
                catch (System.ComponentModel.Win32Exception) { timer.Stop(); Hide(); }
            };
            Closed += delegate { timer.Stop(); };
        }

        internal void MoveTo(Point target)
        {
            start = IsVisible ? current : target;
            goal = target;
            age.Restart();
            UpdatePointer();
            timer.Start();
        }

        void UpdatePointer()
        {
            double ms = age.Elapsed.TotalMilliseconds;
            if (ms >= 1100) { timer.Stop(); Hide(); return; }
            Surface.Opacity = Math.Min(1, (1100 - ms) / 350);
            pulse.ScaleX = pulse.ScaleY = 1 + .42 * Math.Pow(Math.Max(0, 1 - ms / 360), 2);
            Point next = goal + (start - goal) * Math.Pow(Math.Max(0, 1 - ms / 120), 3);
            if (!IsVisible || next != current)
                Place((int)Math.Round(next.X) - dx, (int)Math.Round(next.Y) - dy, 2 * dx, 2 * dy);
            current = next;
        }
    }

    static object Get(Dictionary<string,object> map, string key)
    {
        object value;
        return map != null && map.TryGetValue(key, out value) ? value : null;
    }

    static double Number(object value, double fallback = double.NaN)
    {
        double n;
        return double.TryParse(Convert.ToString(value, CultureInfo.InvariantCulture), NumberStyles.Float,
            CultureInfo.InvariantCulture, out n) && !double.IsNaN(n) && !double.IsInfinity(n) ? n : fallback;
    }

    static bool Pair(object a, object b, out Point point)
    {
        point = new Point(Number(a), Number(b));
        return Math.Abs(point.X) <= int.MaxValue && Math.Abs(point.Y) <= int.MaxValue;
    }

    // Both object[] and ArrayList from JavaScriptSerializer implement IList,
    // including the nested [x,y] pairs. Prefer unit coordinates like MiniSkydive.
    static Point Project(Point p, Size frame, Size display)
    {
        return new Point(Math.Max(0, Math.Min(1, p.X / frame.Width)) * display.Width,
                         Math.Max(0, Math.Min(1, p.Y / frame.Height)) * display.Height);
    }

    static PointCollection Points(IList pairs, Size frame, Size display)
    {
        var points = new PointCollection();
        if (pairs != null) foreach (object item in pairs)
        {
            var pair = item as IList;
            Point p;
            if (pair != null && pair.Count >= 2 && Pair(pair[0], pair[1], out p))
                points.Add(Project(p, frame, display));
        }
        return points;
    }

    static SolidColorBrush Palette(string name)
    {
        int rgb;
        name = name.Trim().ToLowerInvariant();
        switch (name)
        {
            case "coral": rgb=0xff685c; break;
            case "amber": case "yellow": case "gold": rgb=0xffd451; break;
            case "sky": case "blue": case "cyan": case "teal": rgb=0x45b8ff; break;
            case "mint": case "green": case "emerald": case "lime": rgb=0x43dca4; break;
            case "violet": case "purple": case "indigo": rgb=0xac8bff; break;
            case "white": case "cream": rgb=0xffffff; break;
            case "ink": case "black": case "navy": rgb=0x162235; break;
            case "gray": case "grey": case "silver": rgb=0x94a3b8; break;
            case "red": case "crimson": case "maroon": rgb=0xff4149; break;
            case "pink": case "rose": case "magenta": rgb=0xff78ae; break;
            case "orange": case "peach": rgb=0xff923f; break;
            case "brown": case "chocolate": case "tan": case "beige": rgb=0xa16207; break;
            default:
                if (name.Length != 7 || name[0] != '#' || !int.TryParse(name.Substring(1),
                    NumberStyles.HexNumber, CultureInfo.InvariantCulture, out rgb)) rgb=0xff685c;
                break;
        }
        return new SolidColorBrush(Color.FromRgb((byte)(rgb >> 16), (byte)(rgb >> 8), (byte)rgb));
    }

    static UIElement TextMark(string text, Point at, Size display, SolidColorBrush tint, bool bg, bool subtitle)
    {
        Color c = tint.Color;
        bool dark = c.R * 299 + c.G * 587 + c.B * 114 < 112000;
        var box = new Border {
            CornerRadius=new CornerRadius(10), Padding=bg ? new Thickness(12,6,12,6) : new Thickness(0),
            Background=!bg ? null : new SolidColorBrush(dark ? Color.FromArgb(240,250,252,255) : Color.FromArgb(235,14,24,39)),
            MaxWidth=display.Width * (subtitle ? .84 : .65), MaxHeight=display.Height * .8,
            Child=new TextBlock { Text=text, Foreground=tint, FontWeight=FontWeights.SemiBold,
                FontSize=Math.Max(17, Math.Min(28, display.Width / 83)), TextWrapping=TextWrapping.Wrap,
                TextTrimming=TextTrimming.CharacterEllipsis, TextAlignment=subtitle ? TextAlignment.Center : TextAlignment.Left }
        };
        if (!bg)
            box.Effect = new System.Windows.Media.Effects.DropShadowEffect {
                ShadowDepth=0, BlurRadius=4, Color=dark ? Colors.White : Colors.Black
            };
        box.Measure(display);
        double right = display.Width - box.DesiredSize.Width, bottom = display.Height - box.DesiredSize.Height;
        Canvas.SetLeft(box, subtitle ? right / 2 : Math.Max(8, Math.Min(at.X, right - 8)));
        Canvas.SetTop(box, subtitle ? bottom * .88 : Math.Max(8, Math.Min(at.Y, bottom - 8)));
        Panel.SetZIndex(box, subtitle ? 3 : 2);
        return box;
    }

    static void ClearInk()
    {
        if (ink == null) return;
        foreach (UIElement mark in ink.Surface.Children) mark.BeginAnimation(UIElement.OpacityProperty, null);
        ink.Surface.Children.Clear();
        caption = null;
        if (ink.IsVisible) ink.Hide();
    }

    static void AddMark(UIElement mark, bool subtitle, double ttl)
    {
        var surface = ink.Surface;
        if (subtitle)
        {
            if (caption != null)
            {
                caption.BeginAnimation(UIElement.OpacityProperty, null);
                surface.Children.Remove(caption);
            }
            caption = mark;
        }
        surface.Children.Add(mark);
        double fade = Math.Min(ttl * .3, 320);
        var animation = new DoubleAnimation(mark.Opacity, 0, TimeSpan.FromMilliseconds(fade)) {
            BeginTime=TimeSpan.FromMilliseconds(ttl - fade)
        };
        animation.Completed += delegate {
            if (ink == null || !surface.Children.Contains(mark)) return;
            surface.Children.Remove(mark);
            if (caption == mark) caption = null;
            if (surface.Children.Count == 0) ink.Hide();
        };
        mark.BeginAnimation(UIElement.OpacityProperty, animation);
    }

    public static void ShowEvent(Dictionary<string,object> msg)
    {
        string type = Get(msg,"type") as string;
        if (type == "cursor")
        {
            Point target;
            if (!Pair(Get(msg,"x"), Get(msg,"y"), out target)) return;
            if (pointer == null) pointer = new Pointer();
            pointer.MoveTo(target);
            return;
        }
        if (type != "ink") return;
        string shape = Get(msg,"shape") as string;
        if (shape == "clear") { ClearInk(); return; }
        bool subtitle = shape == "caption", marker = shape == "marker";
        if (!subtitle && !marker && shape != "label" && shape != "pen" && shape != "path") return;
        var p = Get(msg,"params") as Dictionary<string,object>;
        var bounds = Get(msg,"bounds") as IList;
        Point origin, pixels;
        if (p == null || bounds == null || bounds.Count < 4 || !Pair(bounds[0],bounds[1],out origin)
            || !Pair(bounds[2],bounds[3],out pixels) || pixels.X < 1 || pixels.Y < 1) return;
        var rect = new Rect(origin.X, origin.Y, pixels.X, pixels.Y);
        if (ink == null) ink = new Layer();
        Size display = new Size(rect.Width * ink.FromPixels.M11, rect.Height * ink.FromPixels.M22);
        double fw = Number(Get(p,"frame_w")), fh = Number(Get(p,"frame_h"));
        Size frame = new Size(fw > 0 ? fw : rect.Width, fh > 0 ? fh : rect.Height);
        Size unit = new Size(1,1);
        var color = Palette(Get(msg,"color") as string ?? (marker ? "amber" : subtitle ? "white" : "coral"));
        UIElement mark;
        if (subtitle || shape == "label")
        {
            string text = Get(p,"text") as string;
            if (string.IsNullOrWhiteSpace(text)) return;
            Point at = new Point();
            if (!subtitle)
            {
                Point pos;
                if (Pair(Get(p,"nx"), Get(p,"ny"), out pos)) at = Project(pos, unit, display);
                else if (Pair(Get(p,"x"), Get(p,"y"), out pos)) at = Project(pos, frame, display);
                else return;
            }
            mark = TextMark(text, at, display, color, subtitle || !Equals(Get(p,"bg"),false), subtitle);
        }
        else
        {
            var points = Points(Get(p,"norm_points") as IList, unit, display);
            if (points.Count < 2) points = Points(Get(p,"points") as IList, frame, display);
            if (points.Count < 2) return;
            double width = Number(Get(p,"width"));
            mark = new Polyline { Points=points, Stroke=color, StrokeThickness=width > 0 ? Math.Min(width,256) : marker ? 36 : 5,
                StrokeStartLineCap=PenLineCap.Round, StrokeEndLineCap=PenLineCap.Round,
                StrokeLineJoin=PenLineJoin.Round, Opacity=marker ? .38 : 1 };
            Panel.SetZIndex(mark, marker ? 0 : 1);
        }
        if (monitor != rect) { ClearInk(); monitor = rect; }
        if (!ink.IsVisible) ink.Place((int)rect.Left, (int)rect.Top, (int)rect.Width, (int)rect.Height);
        double ttl = Number(Get(msg,"ttl_ms"));
        AddMark(mark, subtitle, ttl > 0 ? Math.Min(ttl,20000) : subtitle ? 4500 : 10000);
    }

    public static void Close()
    {
        if (pointer != null) { pointer.Close(); pointer = null; }
        if (ink != null) { ClearInk(); ink.Close(); ink = null; }
    }
}
