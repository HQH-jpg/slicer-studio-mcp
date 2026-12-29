$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
$root=Split-Path -Parent $PSScriptRoot
$frames=[System.Collections.Generic.List[byte[]]]::new()
$sizes=@(16,20,24,32,40,48,64,128,256)
foreach($s in $sizes) {
    $im=[System.Drawing.Bitmap]::new($s,$s)
    $g=[System.Drawing.Graphics]::FromImage($im)
    $g.SmoothingMode=[System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.ScaleTransform($s/64.0,$s/64.0)
    $dark=[System.Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml('#162A46'))
    $back=[System.Drawing.Drawing2D.GraphicsPath]::new()
    foreach($pos in @(@(1,1,180),@(37,1,270),@(37,37,0),@(1,37,90))) { $back.AddArc($pos[0],$pos[1],26,26,$pos[2],90) }
    $back.CloseFigure()
    $g.FillPath($dark,$back)
    foreach($layer in @(@(31,'#31D4B2'),@(21,'#77A9FF'),@(11,'#FFFFFF'))) {
        $y=$layer[0]
        $vertices=[System.Drawing.PointF[]]@([System.Drawing.PointF]::new(10,$y+10),[System.Drawing.PointF]::new(32,$y),[System.Drawing.PointF]::new(54,$y+10),[System.Drawing.PointF]::new(32,$y+20))
        $brush=[System.Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml($layer[1]))
        $outline=[System.Drawing.Pen]::new($dark,3)
        $outline.LineJoin=[System.Drawing.Drawing2D.LineJoin]::Round
        $g.FillPolygon($brush,$vertices)
        $g.DrawPolygon($outline,$vertices)
        $brush.Dispose();$outline.Dispose()
    }
    if($s -eq 128){
        $small=[System.Drawing.Bitmap]::new(128,128,[Drawing.Imaging.PixelFormat]::Format24bppRgb)
        $gfx=[System.Drawing.Graphics]::FromImage($small)
        $gfx.Clear([Drawing.Color]::White)
        $gfx.DrawImage($im,6,6,116,116)
        $small.Save("$root\build\wizard.bmp",[System.Drawing.Imaging.ImageFormat]::Bmp)
        $gfx.Dispose(); $small.Dispose()
    }
    $mem=[System.IO.MemoryStream]::new()
    $im.Save($mem,[System.Drawing.Imaging.ImageFormat]::Png)
    $frames.Add($mem.ToArray())
    $mem.Dispose();$dark.Dispose();$back.Dispose();$g.Dispose();$im.Dispose()
}
$writer=[System.IO.BinaryWriter]::new([System.IO.File]::Create("$root\build\layers.ico"))
try {
  $writer.Write([uint16]0);$writer.Write([uint16]1);$writer.Write([uint16]$sizes.Count)
  $offset=6+16*$sizes.Count
  for($i=0;$i -lt $sizes.Count;$i++) {
    $writer.Write([byte]($sizes[$i]%256));$writer.Write([byte]($sizes[$i]%256))
    $writer.Write([uint16]0);$writer.Write([uint16]1);$writer.Write([uint16]32)
    $writer.Write([uint32]$frames[$i].Length);$writer.Write([uint32]$offset)
    $offset+=$frames[$i].Length
  }
  foreach($bytes in $frames){$writer.Write($bytes)}
} finally {$writer.Dispose()}
