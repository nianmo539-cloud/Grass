using System;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Controls;
namespace Fusion {
sealed partial class Pilot {
    RadialGradientBrush light;
    void InstallHalo(){
        Find<Image>("Leaf").Source=GrassMark.Logo(false);
        var grid=Find<Grid>("HaloHost");var rim=Find<Grid>("Halo");
        light=new RadialGradientBrush{MappingMode=BrushMappingMode.Absolute,RadiusX=110,RadiusY=72};
        light.GradientStops.Add(new GradientStop(Colors.White,0));
        light.GradientStops.Add(new GradientStop(Colors.White,.15));
        light.GradientStops.Add(new GradientStop(System.Windows.Media.Color.FromArgb(160,255,255,255),.5));
        light.GradientStops.Add(new GradientStop(Colors.Transparent,1));
        rim.OpacityMask=light;
        grid.MouseMove+=(s,e)=>TraceGlow(e.GetPosition(rim));
        grid.MouseEnter+=(s,e)=>{TraceGlow(e.GetPosition(rim));rim.BeginAnimation(UIElement.OpacityProperty,new DoubleAnimation(1,TimeSpan.FromMilliseconds(100)));};
        grid.MouseLeave+=delegate{rim.BeginAnimation(UIElement.OpacityProperty,new DoubleAnimation(0,TimeSpan.FromMilliseconds(290)));};
    }
    internal void TraceGlow(Point point){
        light.Center=light.GradientOrigin=point;
        var rim=Find<Grid>("Halo");
        double w=rim.ActualWidth,h=rim.ActualHeight;
        double edge=Math.Min(Math.Min(point.X,w-point.X),Math.Min(point.Y,h-point.Y));
        Find<Border>("LineGlow").Opacity=Math.Max(.22,1-Math.Max(0,edge-7)/42);
    }
}
}
