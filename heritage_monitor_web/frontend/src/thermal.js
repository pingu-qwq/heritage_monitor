const JET_LUT = (() => {
  const lut = new Array(256)
  for (let i = 0; i < 256; i++) {
    const v = i / 255
    let r, g, b
    if (v < 0.125) { r = 0; g = 0; b = 0.5 + v * 4 }
    else if (v < 0.375) { r = 0; g = (v - 0.125) * 4; b = 1 }
    else if (v < 0.625) { r = (v - 0.375) * 4; g = 1; b = 1 - (v - 0.375) * 4 }
    else if (v < 0.875) { r = 1; g = 1 - (v - 0.625) * 4; b = 0 }
    else { r = 1 - (v - 0.875) * 2; g = 0; b = 0 }
    lut[i] = [
      Math.round(Math.max(0, Math.min(255, r * 255))),
      Math.round(Math.max(0, Math.min(255, g * 255))),
      Math.round(Math.max(0, Math.min(255, b * 255))),
    ]
  }
  return lut
})()

export function renderThermal(canvas, pixels, tMin, tMax, tAvg, anomaly) {
  const ctx = canvas.getContext('2d')
  const srcW = 32, srcH = 24
  const outW = canvas.width, outH = canvas.height

  const range = tMax - tMin || 1
  const norm = new Float32Array(768)
  for (let i = 0; i < 768; i++) {
    norm[i] = Math.max(0, Math.min(1, (pixels[i] - tMin) / range))
  }

  const imageData = ctx.createImageData(outW, outH)
  const scaleX = srcW / outW
  const scaleY = srcH / outH

  for (let dy = 0; dy < outH; dy++) {
    const sy = dy * scaleY
    const iy0 = Math.floor(sy)
    const iy1 = Math.min(srcH - 1, iy0 + 1)
    const fy = sy - iy0

    for (let dx = 0; dx < outW; dx++) {
      const sx = dx * scaleX
      const ix0 = Math.floor(sx)
      const ix1 = Math.min(srcW - 1, ix0 + 1)
      const fx = sx - ix0

      const v00 = norm[iy0 * srcW + ix0]
      const v10 = norm[iy0 * srcW + ix1]
      const v01 = norm[iy1 * srcW + ix0]
      const v11 = norm[iy1 * srcW + ix1]

      const v = (v00 * (1 - fx) + v10 * fx) * (1 - fy) +
                (v01 * (1 - fx) + v11 * fx) * fy

      const idx = Math.round(v * 255)
      const [cr, cg, cb] = JET_LUT[Math.max(0, Math.min(255, idx))]

      const pidx = (dy * outW + dx) * 4
      imageData.data[pidx] = cr
      imageData.data[pidx + 1] = cg
      imageData.data[pidx + 2] = cb
      imageData.data[pidx + 3] = 255
    }
  }
  ctx.putImageData(imageData, 0, 0)

  const fontSize = Math.max(12, Math.min(16, outH / 22))
  ctx.font = `bold ${fontSize}px Consolas, monospace`
  ctx.shadowColor = 'rgba(0,0,0,0.8)'
  ctx.shadowBlur = 4

  const lineH = fontSize + 8
  ctx.fillStyle = '#00ffff'; ctx.fillText(`Max: ${tMax.toFixed(1)}C`, 10, lineH)
  ctx.fillStyle = '#ff4444'; ctx.fillText(`Min: ${tMin.toFixed(1)}C`, 10, lineH * 2)
  ctx.fillStyle = '#ffffff'; ctx.fillText(`Avg: ${tAvg.toFixed(1)}C`, 10, lineH * 3)
  ctx.fillStyle = anomaly > 8 ? '#ffff00' : '#cccccc'
  ctx.fillText(`Anom: +${anomaly.toFixed(1)}C`, 10, lineH * 4)

  ctx.shadowBlur = 0
}
