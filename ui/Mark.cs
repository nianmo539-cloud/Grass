using System;
using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Collections.Generic;
namespace Fusion {
static class GrassMark {
    static Color C(string s){return (Color)ColorConverter.ConvertFromString(s);}
    static LinearGradientBrush G(string a,string b){return new LinearGradientBrush(C(a),C(b),new Point(.25,0),new Point(.75,1));}
    public static DrawingImage Logo(bool tile){
        var d=new DrawingGroup();using(var g=d.Open()){
            g.DrawRoundedRectangle(tile?(Brush)G("#153637","#071318"):Brushes.Transparent,null,new Rect(0,0,100,100),24,24);
            if(tile)g.DrawRoundedRectangle(null,new Pen(G("#558579","#294849"),1.5),new Rect(1,1,98,98),23,23);
            g.DrawGeometry(G("#D3FFC5","#39EFA2"),null,Geometry.Parse("M 43,78 C 41,40 57,21 83,16 C 84,41 67,67 43,78 Z"));
            g.DrawGeometry(G("#97FCE1","#0EBD94"),null,Geometry.Parse("M 36,76 C 18,63 14,45 16,28 C 32,34 41,44 40,52 Q 36,64 36,76 Z"));
            g.DrawGeometry(G("#75FFF2","#29A3E7"),null,Geometry.Parse("M 48,83 Q 64,72 72,56 Q 80,52 90,52 Q 80,80 48,83 Z"));
        }d.Freeze();return new DrawingImage(d);
    }
#if BUILD_ICON
    [STAThread] static void Main(){
        int[] sizes={16,20,24,32,40,48,64,96,128,256};var images=new List<byte[]>();
        foreach(int n in sizes){var v=new DrawingVisual();using(var g=v.RenderOpen()){g.DrawImage(Logo(true),new Rect(0,0,n,n));}
            var b=new RenderTargetBitmap(n,n,96,96,PixelFormats.Pbgra32);b.Render(v);var e=new PngBitmapEncoder();e.Frames.Add(BitmapFrame.Create(b));using(var ms=new MemoryStream()){e.Save(ms);images.Add(ms.ToArray());}}
        using(var f=new BinaryWriter(File.Create("App.ico"))){f.Write((short)0);f.Write((short)1);f.Write((short)sizes.Length);int off=6+sizes.Length*16;
        for(int i=0;i<sizes.Length;i++){f.Write((byte)sizes[i]);f.Write((byte)sizes[i]);f.Write((short)0);f.Write((short)1);f.Write((short)32);f.Write(images[i].Length);f.Write(off);off+=images[i].Length;}
        foreach(var b in images)f.Write(b);}
        File.WriteAllBytes("checks/mark.png",images[images.Count-1]);
    }
#endif
}
}

