// Layout and draw JSON batches from test/mac_engines.py using the exact font file.
import CoreGraphics
import CoreText
import Foundation

struct Batch: Decodable {
    let path: String
    let lang: String
    let texts: [String]
}

struct Glyph: Encodable {
    let name: String
    let index: Int
    let x: CGFloat
    let y: CGFloat
    let advance: CGFloat
}

struct Layout: Encodable {
    let glyphs: [Glyph]
    let width: Double
    let colors: [Int]
}

func layout(_ text: String, _ font: CTFont, _ lang: String) -> Layout {
    let attributes: [NSAttributedString.Key: Any] = [
        NSAttributedString.Key(kCTFontAttributeName as String): font,
        NSAttributedString.Key(kCTLanguageAttributeName as String): lang,
    ]
    let line = CTLineCreateWithAttributedString(NSAttributedString(string: text, attributes: attributes))
    let width = CTLineGetTypographicBounds(line, nil, nil, nil)
    var output: [Glyph] = []
    for run in CTLineGetGlyphRuns(line) as! [CTRun] {
        let runFont = (CTRunGetAttributes(run) as NSDictionary)[kCTFontAttributeName] as! CTFont
        let graphics = CTFontCopyGraphicsFont(runFont, nil)
        let count = CTRunGetGlyphCount(run)
        let range = CFRange(location: 0, length: count)
        var glyphs = [CGGlyph](repeating: 0, count: count)
        var indices = [CFIndex](repeating: 0, count: count)
        var positions = [CGPoint](repeating: .zero, count: count)
        var advances = [CGSize](repeating: .zero, count: count)
        CTRunGetGlyphs(run, range, &glyphs)
        CTRunGetStringIndices(run, range, &indices)
        CTRunGetPositions(run, range, &positions)
        CTFontGetAdvancesForGlyphs(runFont, .horizontal, glyphs, &advances, count)
        for i in glyphs.indices {
            let name = graphics.name(for: glyphs[i]).map { $0 as String } ?? "gid\(glyphs[i])"
            output.append(Glyph(name: name, index: indices[i], x: positions[i].x,
                                y: positions[i].y, advance: advances[i].width))
        }
    }

    // Spot-check that colored outlines survive CTLineDraw, independent of GSUB.
    let pixelsWide = Int(ceil(width)) + 24
    let canvas = CGContext(data: nil, width: pixelsWide, height: 116, bitsPerComponent: 8,
                           bytesPerRow: pixelsWide * 4, space: CGColorSpaceCreateDeviceRGB(),
                           bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    canvas.setFillColor(gray: 1, alpha: 1)
    canvas.fill(CGRect(x: 0, y: 0, width: pixelsWide, height: 116))
    canvas.textPosition = CGPoint(x: 12, y: 54)
    CTLineDraw(line, canvas)
    let bytes = canvas.data!.assumingMemoryBound(to: UInt8.self)
    var counts = [0, 0, 0]
    for i in stride(from: 0, to: pixelsWide * 116 * 4, by: 4) {
        let r = Int(bytes[i]), g = Int(bytes[i + 1]), b = Int(bytes[i + 2])
        if r > max(g, b) + 45 { counts[0] += 1 }
        if b > max(r, g) + 45 { counts[1] += 1 }
        if g > max(r, b) + 45 { counts[2] += 1 }
    }
    return Layout(glyphs: output, width: width, colors: counts)
}

let batches = try JSONDecoder().decode([Batch].self, from: FileHandle.standardInput.readDataToEndOfFile())
let results = try batches.map { batch in
    let url = URL(fileURLWithPath: batch.path)
    guard let provider = CGDataProvider(url: url as CFURL), let graphics = CGFont(provider) else {
        throw CocoaError(.fileReadCorruptFile, userInfo: [NSURLErrorKey: url])
    }
    let font = CTFontCreateWithGraphicsFont(graphics, 48, nil, nil)
    return batch.texts.map { layout($0, font, batch.lang) }
}
try FileHandle.standardOutput.write(contentsOf: JSONEncoder().encode(results))
