/* SoAI - Repeating wet road with broken reflections of the two rails [frontend/assets/ts/features/about/neonrun/asphalt.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requireDocument } from '@core/environment/public.ts';
import { canvasBrush } from '@features/about/neonrun/canvas.ts';

const width = 896;
const rows = 256;

function sample(values: Float32Array, index: number): number {
    const value = values[index];
    if (value === undefined) throw new RangeError('Road texture sample outside tile');
    return value;
}

function addGrain(surface: Float32Array, cellWidth: number, cellHeight: number, strength: number, random: () => number): void {
    const stride = Math.ceil(width / cellWidth) + 1;
    const samples = new Float32Array(stride * (Math.ceil(rows / cellHeight) + 1));
    for (let index = 0; index < samples.length; index++) samples[index] = (random() - 0.5) * strength;

    for (let row = 0; row < rows; row++) {
        const top = Math.floor(row / cellHeight) * stride;
        const vertical = (row % cellHeight) / cellHeight;
        for (let column = 0; column < width; column++) {
            const left = top + Math.floor(column / cellWidth);
            const horizontal = (column % cellWidth) / cellWidth;
            const topLeft = sample(samples, left);
            const bottomLeft = sample(samples, left + stride);
            const near = topLeft + (sample(samples, left + 1) - topLeft) * horizontal;
            const far = bottomLeft + (sample(samples, left + stride + 1) - bottomLeft) * horizontal;
            const index = row * width + column;
            surface[index] = sample(surface, index) + (near + (far - near) * vertical);
        }
    }
}

function reflections(random: () => number): Float32Array {
    const light = new Float32Array(width);
    for (let column = 0; column < width; column++) {
        const lane = Math.abs((column / width) * 2 - 1);
        light[column] = 0.59 * Math.exp(-(((lane - 0.76) / 0.29) ** 2)) + 0.18 * Math.exp(-(((lane - 0.38) / 0.075) ** 2));
    }
    for (let streak = 0; streak < 144; streak++) {
        const center = random() * width;
        const radius = 0.7 + random() * 3;
        const intensity = 0.05 + random() * 0.4;
        for (let column = Math.max(0, Math.ceil(center - radius)); column <= Math.min(width - 1, center + radius); column++) {
            light[column] = sample(light, column) + intensity * (1 - Math.abs(column - center) / radius);
        }
    }
    return light;
}

export function createAsphalt(night: boolean, random: () => number): HTMLCanvasElement {
    const tile = requireDocument().createElement('canvas');
    tile.width = width;
    tile.height = rows * 2;
    const brush = canvasBrush(tile);
    const strip = brush.createImageData(width, rows);
    const pixels = strip.data;
    const surface = new Float32Array(width * rows);
    addGrain(surface, 28, 5, 1.15, random);
    addGrain(surface, 9, 2, 1.35, random);
    addGrain(surface, 4, 1, 1.08, random);
    const light = reflections(random);

    const sky = new Float32Array(width);
    for (let column = 0; column < width; column++) {
        const center = column / width - 0.5;
        sky[column] = 0.34 * Math.exp(-center * center * 94);
    }

    for (let index = 0; index < surface.length; index++) {
        const column = index % width;
        const noise = sample(surface, index) + (random() - 0.5) * 0.58;
        const source = Math.max(0, Math.min(width - 1, Math.round(column + noise * 13)));
        const glow = sample(light, source) * Math.max(0, 0.94 + noise * 0.95);
        const base = Math.max(0, 1 + noise * 0.81);
        const offset = index * 4;
        if (night) {
            const shine = base * 0.11 + glow * 0.88;
            pixels[offset] = 5 + shine * 204;
            pixels[offset + 1] = 6 + shine * 127;
            pixels[offset + 2] = 10 + shine * 43;
        } else {
            const left = source < width / 2;
            const silver = Math.max(0, noise - 0.56) ** 2 * 62;
            const sunset = sample(sky, source) * base;
            pixels[offset] = 11 + base * 22 + glow * (left ? 3 : 249) + silver + sunset * 186;
            pixels[offset + 1] = 7 + base * 14 + glow * (left ? 155 : 11) + silver + sunset * 36;
            pixels[offset + 2] = 22 + base * 33 + glow * (left ? 251 : 151) + silver + sunset * 61;
        }
        pixels[offset + 3] = 255;
    }
    brush.putImageData(strip, 0, 0);
    brush.translate(0, tile.height);
    brush.scale(1, -1);
    brush.drawImage(tile, 0, 0, width, rows, 0, 0, width, rows);
    return tile;
}
