/**
 * SAMPLE DATA FOR MOCK MODE ONLY (VITE_USE_MOCK_API=true).
 *
 * Draws a tiny five-slide PDF in the browser so the lecture viewer has a real
 * file to show without any backend. Nothing here is used in a real build.
 */

const PAGE_WIDTH = 960
const PAGE_HEIGHT = 540

type Font = 'F1' | 'F2' | 'F3' // regular, bold, oblique
type Rgb = [number, number, number]

const INK: Rgb = [0.1, 0.1, 0.14]
const GREY: Rgb = [0.45, 0.45, 0.5]
const FAINT: Rgb = [0.8, 0.8, 0.83]
const ACCENT: Rgb = [0.05, 0.14, 0.25] // Notre Dame navy, like the app's accent

const n = (value: number) => Number(value.toFixed(2)).toString()

function escapeText(text: string): string {
  return text.replace(/[\\()]/g, (char) => `\\${char}`)
}

/** Collects PDF drawing commands for one page. Origin is the bottom-left corner. */
class Page {
  private ops: string[] = []

  text(x: number, y: number, size: number, value: string, font: Font = 'F1', color: Rgb = INK): this {
    this.ops.push(
      `${color.map(n).join(' ')} rg`,
      `BT /${font} ${n(size)} Tf ${n(x)} ${n(y)} Td (${escapeText(value)}) Tj ET`,
    )
    return this
  }

  rect(x: number, y: number, w: number, h: number, color: Rgb): this {
    this.ops.push(`${color.map(n).join(' ')} rg`, `${n(x)} ${n(y)} ${n(w)} ${n(h)} re f`)
    return this
  }

  line(x1: number, y1: number, x2: number, y2: number, color: Rgb = INK, width = 1.2): this {
    this.ops.push(
      `${color.map(n).join(' ')} RG`,
      `${n(width)} w`,
      `${n(x1)} ${n(y1)} m ${n(x2)} ${n(y2)} l S`,
    )
    return this
  }

  circle(cx: number, cy: number, r: number, color: Rgb = INK, width = 1.5): this {
    const k = 0.5523 * r
    this.ops.push(
      `${color.map(n).join(' ')} RG`,
      `${n(width)} w`,
      `${n(cx + r)} ${n(cy)} m`,
      `${n(cx + r)} ${n(cy + k)} ${n(cx + k)} ${n(cy + r)} ${n(cx)} ${n(cy + r)} c`,
      `${n(cx - k)} ${n(cy + r)} ${n(cx - r)} ${n(cy + k)} ${n(cx - r)} ${n(cy)} c`,
      `${n(cx - r)} ${n(cy - k)} ${n(cx - k)} ${n(cy - r)} ${n(cx)} ${n(cy - r)} c`,
      `${n(cx + k)} ${n(cy - r)} ${n(cx + r)} ${n(cy - k)} ${n(cx + r)} ${n(cy)} c S`,
    )
    return this
  }

  /** Title, accent mark and footer shared by every sample slide. */
  frame(title: string, pageNumber: number, pageCount: number): this {
    this.rect(60, 452, 6, 40, ACCENT)
    this.text(82, 460, 32, title, 'F2')
    this.line(60, 50, 900, 50, FAINT, 1)
    this.text(60, 30, 11, 'Sample lecture (mock mode) - Conditional Probability and Bayes\' Theorem', 'F1', GREY)
    this.text(868, 30, 11, `${pageNumber} / ${pageCount}`, 'F1', GREY)
    return this
  }

  toStream(): string {
    return this.ops.join('\n')
  }
}

/** Assembles a minimal, valid PDF 1.4 file from page content streams (ASCII only). */
export function buildPdf(pageStreams: string[]): Uint8Array {
  const objects: string[] = []
  const pageId = (index: number) => 6 + index * 2
  const contentId = (index: number) => 7 + index * 2

  objects.push('<< /Type /Catalog /Pages 2 0 R >>')
  objects.push(
    `<< /Type /Pages /Kids [${pageStreams.map((_, i) => `${pageId(i)} 0 R`).join(' ')}] /Count ${pageStreams.length} >>`,
  )
  for (const baseFont of ['Helvetica', 'Helvetica-Bold', 'Helvetica-Oblique']) {
    objects.push(
      `<< /Type /Font /Subtype /Type1 /BaseFont /${baseFont} /Encoding /WinAnsiEncoding >>`,
    )
  }
  pageStreams.forEach((stream, i) => {
    objects.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${PAGE_WIDTH} ${PAGE_HEIGHT}] ` +
        `/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> /Contents ${contentId(i)} 0 R >>`,
    )
    objects.push(`<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`)
  })

  let output = '%PDF-1.4\n'
  const offsets: number[] = []
  objects.forEach((body, i) => {
    offsets.push(output.length)
    output += `${i + 1} 0 obj\n${body}\nendobj\n`
  })
  const xrefStart = output.length
  output += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`
  for (const offset of offsets) {
    output += `${String(offset).padStart(10, '0')} 00000 n \n`
  }
  output += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefStart}\n%%EOF\n`

  // Every character is ASCII, so one character is exactly one byte.
  return new TextEncoder().encode(output)
}

/** The five slides that match the sample explanations in sampleData.ts. */
export function buildSampleLecturePdf(): Uint8Array {
  const total = 5

  const slide1 = new Page()
    .frame('Conditional Probability', 1, total)
    .text(82, 398, 20, 'How likely is A once we know that B has happened?')
    .text(110, 302, 26, 'P(A | B)  =', 'F3')
    .text(276, 322, 24, 'P(A and B)', 'F3')
    .line(270, 312, 408, 312, INK, 1.4)
    .text(312, 284, 24, 'P(B)', 'F3')
    .text(428, 302, 20, ',   P(B) > 0')
    .circle(690, 300, 78, ACCENT)
    .circle(780, 300, 78, INK)
    .text(648, 293, 22, 'A', 'F2', ACCENT)
    .text(808, 293, 22, 'B', 'F2')
    .text(712, 296, 12, 'A and B', 'F1', GREY)
    .text(82, 205, 18, '-  Knowing B shrinks the sample space to the outcomes inside B.')
    .text(82, 175, 18, '-  Only the part of A that overlaps B still counts.')
    .text(82, 125, 18, 'Example: draw one card from a 52-card deck', 'F2')
    .text(82, 95, 18, 'P(King | Face card) = 4 / 12 = 1 / 3')

  const slide2 = new Page()
    .frame("Bayes' Theorem", 2, total)
    .text(82, 398, 20, 'Turns P(B | A) around into P(A | B).')
    .text(110, 302, 26, 'P(A | B)  =', 'F3')
    .text(274, 322, 24, 'P(B | A) P(A)', 'F3')
    .line(268, 312, 432, 312, INK, 1.4)
    .text(322, 284, 24, 'P(B)', 'F3')
    .text(520, 338, 16, 'P(A)', 'F2')
    .text(610, 338, 16, 'prior: belief before the evidence')
    .text(520, 308, 16, 'P(B | A)', 'F2')
    .text(610, 308, 16, 'likelihood: how well A explains B')
    .text(520, 278, 16, 'P(A | B)', 'F2')
    .text(610, 278, 16, 'posterior: belief after the evidence')
    .text(82, 205, 18, 'Law of total probability', 'F2')
    .text(82, 173, 18, 'P(B) = P(B | A) P(A) + P(B | not A) P(not A)')
    .text(82, 120, 15, 'Use it to work out the denominator when P(B) is not given directly.', 'F1', GREY)

  // Drawn twice: as slide 3, and again as slide 4 with a little added (a "build").
  const medicalTest = (pageNumber: number) => new Page()
    .frame('Worked Example: Medical Test', pageNumber, total)
    .text(82, 404, 18, '-  1% of patients have the disease (prevalence).')
    .text(82, 376, 18, '-  The test detects 95% of true cases (sensitivity).')
    .text(82, 348, 18, '-  5% of healthy patients still test positive (false positives).')
    .text(82, 304, 18, 'A patient tests positive. What is P(Disease | Positive)?', 'F2')
    // Probability tree
    .line(440, 170, 540, 215, ACCENT)
    .line(440, 170, 540, 125, INK)
    .line(540, 215, 650, 240, ACCENT)
    .line(540, 215, 650, 195, FAINT)
    .line(540, 125, 650, 150, INK)
    .line(540, 125, 650, 100, FAINT)
    .text(452, 204, 12, 'Disease 0.01', 'F1', ACCENT)
    .text(452, 128, 12, 'Healthy 0.99')
    .text(572, 236, 11, '+ 0.95', 'F1', ACCENT)
    .text(572, 192, 11, '- 0.05', 'F1', GREY)
    .text(572, 146, 11, '+ 0.05')
    .text(572, 98, 11, '- 0.95', 'F1', GREY)
    .text(660, 236, 12, 'Positive:  0.01 x 0.95 = 0.0095', 'F2', ACCENT)
    .text(660, 191, 12, 'Negative', 'F1', GREY)
    .text(660, 146, 12, 'Positive:  0.99 x 0.05 = 0.0495', 'F2')
    .text(660, 96, 12, 'Negative', 'F1', GREY)
    .text(82, 240, 18, 'P(D | +) = 0.0095 / (0.0095 + 0.0495)')
    .text(82, 208, 20, '= 0.161, about 16%', 'F2')
    .text(82, 160, 14, 'Most positive results are false alarms,', 'F1', GREY)
    .text(82, 141, 14, 'because the disease is rare.', 'F1', GREY)
    // A deliberately illegible scribble, matched by the "unreadable notes" sample text.
    .line(846, 78, 858, 70, FAINT, 0.8)
    .line(858, 70, 866, 80, FAINT, 0.8)
    .line(866, 80, 878, 68, FAINT, 0.8)
    .line(878, 68, 890, 79, FAINT, 0.8)
    .line(850, 64, 888, 62, FAINT, 0.8)

  const slide3 = medicalTest(3)

  // The lecturer shows slide 3 again with the counts added and a box round the two positives.
  const slide4 = medicalTest(4)
    .line(654, 254, 884, 254, ACCENT, 1.4)
    .line(884, 254, 884, 136, ACCENT, 1.4)
    .line(884, 136, 654, 136, ACCENT, 1.4)
    .line(654, 136, 654, 254, ACCENT, 1.4)
    .text(82, 76, 16, 'Out of 10,000 patients: 95 true positives, 495 false positives', 'F2', ACCENT)

  // A section divider: a heading in the middle of the page and nothing to study.
  const slide5 = new Page()
    .rect(60, 262, 6, 52, ACCENT)
    .text(86, 276, 40, 'Part 2: Independent Events', 'F2')
    .text(88, 236, 18, 'Next lecture', 'F1', GREY)
    .line(60, 50, 900, 50, FAINT, 1)
    .text(60, 30, 11, "Sample lecture (mock mode) - Conditional Probability and Bayes' Theorem", 'F1', GREY)
    .text(868, 30, 11, `5 / ${total}`, 'F1', GREY)

  return buildPdf([slide1, slide2, slide3, slide4, slide5].map((slide) => slide.toStream()))
}
