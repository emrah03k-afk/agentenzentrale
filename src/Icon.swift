import Cocoa
let dir = CommandLine.arguments[1]
try FileManager.default.createDirectory(atPath:dir,withIntermediateDirectories:true)
for (size,name) in [(16,"icon_16x16"),(32,"icon_16x16@2x"),(32,"icon_32x32"),(64,"icon_32x32@2x"),(128,"icon_128x128"),(256,"icon_128x128@2x"),(256,"icon_256x256"),(512,"icon_256x256@2x"),(512,"icon_512x512"),(1024,"icon_512x512@2x")] {
 let rep = NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:size,pixelsHigh:size,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
 NSGraphicsContext.saveGraphicsState()
 NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep:rep)
 let scale = CGFloat(size)/1024
 let transform = NSAffineTransform(); transform.scale(by:scale);transform.concat()
 NSColor(calibratedRed:0.08,green:0.18,blue:0.21,alpha:1).setFill()
 NSBezierPath(roundedRect:NSRect(x:40,y:40,width:944,height:944),xRadius:210,yRadius:210).fill()
 for (x,y,a) in [(252.0,252.0,1.0),(552,252,1),(252,552,1),(552,552,0.4)] {
  NSColor(calibratedRed:0.49,green:0.84,blue:0.70,alpha:a).setFill()
  NSBezierPath(roundedRect:NSRect(x:x,y:y,width:220,height:220),xRadius:56,yRadius:56).fill()
 }
 NSGraphicsContext.restoreGraphicsState()
 try rep.representation(using:.png,properties:[:])!.write(to:URL(fileURLWithPath:dir+"/"+name+".png"))
}
