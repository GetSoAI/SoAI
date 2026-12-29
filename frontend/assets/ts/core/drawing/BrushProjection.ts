/* SoAI - Soft color brush projection against committed ink [frontend/assets/ts/core/drawing/BrushProjection.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { DrawingInkOperation } from '@core/drawing/drawingCatalog.ts';
import type { DrawingPoint, DrawingStrokeOperation } from '@core/drawing/drawingRecords.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { parseHexColor } from '@core/theme/colorSpace.ts';

type BrushStroke = DrawingStrokeOperation<'brush'>;
type BrushColor = readonly [number, number, number];
type BrushTile = {
    left: number;
    top: number;
    base: ImageData;
    overlay: ImageData;
    localPigment: Uint8ClampedArray | null;
    weights: Float32Array;
    carried: Float32Array | null;
};

const TILE_SIZE = 64;
const PIGMENT_CHANNELS: readonly (0 | 1 | 2)[] = [0, 1, 2];
const interpolate = (first: number, second: number, fraction: number): number => first + (second - first) * fraction;
const smooth = (fraction: number): number => fraction * fraction * (3 - 2 * fraction);
const mixPigment = (first: number, second: number): number => Math.sqrt((first + 16) * (second + 16)) - 16;
const interpolateColor = (first: BrushColor, second: BrushColor, fraction: number): BrushColor => [interpolate(first[0], second[0], fraction), interpolate(first[1], second[1], fraction), interpolate(first[2], second[2], fraction)];

const isBrushStroke = (operation: DrawingInkOperation): operation is BrushStroke => operation.type === 'stroke' && operation.tool === 'brush';

const filterBrushPigment = (source: ImageData, radius: number): Uint8ClampedArray | null => {
    const { data } = source;
    let firstAlpha = 3;
    while (firstAlpha < data.length && data[firstAlpha] === 0) firstAlpha += 4;
    if (firstAlpha >= data.length) return null;

    const stride = (source.width + 1) * 4;
    const totals = new Uint32Array(stride * (source.height + 1));
    const firstInkRow = Math.floor(firstAlpha / (source.width * 4));
    const running = [0, 0, 0, 0];
    for (let row = firstInkRow; row < source.height; row += 1) {
        running.fill(0);
        for (let column = 0; column < source.width; column += 1) {
            const sample = (row * source.width + column) * 4;
            const prefix = (row + 1) * stride + (column + 1) * 4;
            const alpha = data[sample + 3] ?? 0;
            running[3] = (running[3] ?? 0) + alpha;
            totals[prefix + 3] = (totals[prefix - stride + 3] ?? 0) + (running[3] ?? 0);
            for (const channel of PIGMENT_CHANNELS) {
                running[channel] = (running[channel] ?? 0) + (data[sample + channel] ?? 0) * alpha;
                totals[prefix + channel] = (totals[prefix - stride + channel] ?? 0) + (running[channel] ?? 0);
            }
        }
    }
    const width = source.width - radius * 2;
    const height = source.height - radius * 2;
    const result = new Uint8ClampedArray(width * height * 4);
    const diameter = radius * 2 + 1;
    const area = diameter * diameter;
    const horizontal = diameter * 4;
    for (let row = 0; row < height; row += 1) {
        for (let column = 0; column < width; column += 1) {
            const start = row * stride + column * 4;
            const lower = start + diameter * stride;
            const windowTotal = (channel: number): number => (totals[lower + horizontal + channel] ?? 0) - (totals[lower + channel] ?? 0) - (totals[start + horizontal + channel] ?? 0) + (totals[start + channel] ?? 0);
            const alpha = windowTotal(3);
            if (!alpha) continue;
            const pixel = (row * width + column) * 4;
            result[pixel + 3] = alpha / area;
            for (const channel of PIGMENT_CHANNELS) result[pixel + channel] = windowTotal(channel) / alpha;
        }
    }
    return result;
};

class BrushProjection {
    readonly #ink: CanvasRenderingContext2D;
    readonly #overlay: CanvasRenderingContext2D;
    readonly #radius: number;
    readonly #outer: number;
    readonly #feather: number;
    readonly #spacing: number;
    readonly #localRadius: number;
    readonly #pigmentRadius: number;
    readonly #selected: BrushColor;
    readonly #tiles = new Map<number, BrushTile>();
    readonly #dirty = new Set<BrushTile>();
    #processed = 0;
    #lastPoint: DrawingPoint | null = null;
    #phase = 0;
    #stationDistance = 0;
    #contact: { distance: number; color: BrushColor; strength: number } | null = null;

    constructor(ink: CanvasRenderingContext2D, overlay: CanvasRenderingContext2D, stroke: BrushStroke) {
        if (!Number.isFinite(stroke.width) || stroke.width <= 0) throw new Error('Invalid brush width');
        this.#ink = ink;
        this.#overlay = overlay;
        overlay.canvas.width = ink.canvas.width;
        overlay.canvas.height = ink.canvas.height;
        this.#radius = stroke.width / 2;
        this.#outer = this.#radius + 0.5;
        this.#feather = Math.max(1, 0.28 * this.#radius + 0.5);
        this.#spacing = Math.max(0.5, stroke.width / 8);
        this.#localRadius = clampNumber(Math.round(this.#radius / 5), 1, 6);
        this.#pigmentRadius = this.#outer + this.#spacing;
        const { red, green, blue } = parseHexColor(stroke.color);
        this.#selected = [red, green, blue];
    }

    extend(points: readonly DrawingPoint[]): void {
        for (let index = this.#processed; index < points.length; index += 1) {
            const point = points[index];
            if (!point || !Number.isFinite(point.x) || !Number.isFinite(point.y)) throw new Error('Invalid brush point');
            const previous = this.#lastPoint;
            if (previous) this.#sweepSegment(previous, point);
            else {
                this.#sweep(point, point);
                this.#sampleStation(point);
                this.#deposit(point, this.#selected);
            }
            this.#lastPoint = point;
        }
        this.#processed = points.length;
        for (const tile of this.#dirty) this.#flushTile(tile);
        this.#dirty.clear();
    }

    drawTo(context: CanvasRenderingContext2D): void {
        context.drawImage(this.#overlay.canvas, 0, 0);
    }

    dispose(): void {
        this.#overlay.canvas.width = 0;
        this.#overlay.canvas.height = 0;
        this.#dirty.clear();
        this.#tiles.clear();
    }

    #tile(column: number, row: number): BrushTile {
        const { width, height } = this.#ink.canvas;
        const key = row * Math.ceil(width / TILE_SIZE) + column;
        const existing = this.#tiles.get(key);
        if (existing) return existing;
        const left = column * TILE_SIZE;
        const top = row * TILE_SIZE;
        const tileWidth = Math.min(TILE_SIZE, width - left);
        const tileHeight = Math.min(TILE_SIZE, height - top);
        const padding = this.#localRadius;
        const base = this.#ink.getImageData(left - padding, top - padding, tileWidth + padding * 2, tileHeight + padding * 2);
        const tile = {
            left,
            top,
            base,
            localPigment: filterBrushPigment(base, padding),
            overlay: this.#overlay.createImageData(tileWidth, tileHeight),
            weights: new Float32Array(tileWidth * tileHeight),
            carried: null
        };
        this.#tiles.set(key, tile);
        return tile;
    }

    #sampleStation(point: DrawingPoint): BrushColor {
        const offset = this.#radius / 2;
        const taps = [point, { x: point.x + offset, y: point.y }, { x: point.x - offset, y: point.y }, { x: point.x, y: point.y + offset }, { x: point.x, y: point.y - offset }];
        let alpha = 0;
        const weighted: [number, number, number] = [0, 0, 0];
        for (const tap of taps) {
            const pixelX = Math.floor(tap.x);
            const pixelY = Math.floor(tap.y);
            if (pixelX < 0 || pixelY < 0 || pixelX >= this.#ink.canvas.width || pixelY >= this.#ink.canvas.height) continue;
            const tile = this.#tile(Math.floor(pixelX / TILE_SIZE), Math.floor(pixelY / TILE_SIZE));
            const index = ((pixelY - tile.top + this.#localRadius) * tile.base.width + pixelX - tile.left + this.#localRadius) * 4;
            const weight = (tile.base.data[index + 3] ?? 0) / 255;
            alpha += weight;
            for (const channel of PIGMENT_CHANNELS) weighted[channel] += weight * (tile.base.data[index + channel] ?? 0);
        }
        const contact = this.#contact;
        const retained = contact ? contact.strength * smooth(clampNumber(1 - (this.#stationDistance - contact.distance) / (4 * this.#radius), 0, 1)) : 0;
        if (alpha > 0) {
            const pickup = alpha / taps.length;
            const pigment: BrushColor = [mixPigment(this.#selected[0], weighted[0] / alpha), mixPigment(this.#selected[1], weighted[1] / alpha), mixPigment(this.#selected[2], weighted[2] / alpha)];
            const color = contact && retained > 0 ? interpolateColor(contact.color, pigment, pickup / (pickup + retained * (1 - pickup))) : pigment;
            const strength = Math.max(pickup, retained);
            this.#contact = { distance: this.#stationDistance, color, strength };
            return interpolateColor(this.#selected, color, strength);
        }
        return contact && retained > 0 ? interpolateColor(this.#selected, contact.color, retained) : this.#selected;
    }

    #sweepSegment(start: DrawingPoint, end: DrawingPoint): void {
        const length = Math.hypot(end.x - start.x, end.y - start.y);
        let traveled = 0;
        this.#sweepSegmentCoverage(start, end, length);
        while (traveled < length) {
            const remaining = length - traveled;
            const toStation = this.#spacing - this.#phase;
            if (toStation > remaining) {
                this.#phase += remaining;
                break;
            }
            traveled += toStation;
            const fraction = traveled / length;
            const station = { x: interpolate(start.x, end.x, fraction), y: interpolate(start.y, end.y, fraction) };
            this.#phase = 0;
            this.#stationDistance += this.#spacing;
            this.#deposit(station, this.#sampleStation(station));
        }
    }

    #sweepSegmentCoverage(start: DrawingPoint, end: DrawingPoint, length: number): void {
        const sections = Math.max(1, Math.ceil(length / (TILE_SIZE / 2)));
        let from = start;
        for (let section = 1; section <= sections; section += 1) {
            const to = section === sections ? end : { x: interpolate(start.x, end.x, section / sections), y: interpolate(start.y, end.y, section / sections) };
            this.#sweep(from, to);
            from = to;
        }
    }

    #visitPixels(start: DrawingPoint, end: DrawingPoint, radius: number, visit: (tile: BrushTile, pixel: number, distanceRatioSquared: number) => boolean): void {
        const { width, height } = this.#ink.canvas;
        const left = Math.max(0, Math.floor(Math.min(start.x, end.x) - radius));
        const right = Math.min(width, Math.ceil(Math.max(start.x, end.x) + radius));
        const top = Math.max(0, Math.floor(Math.min(start.y, end.y) - radius));
        const bottom = Math.min(height, Math.ceil(Math.max(start.y, end.y) + radius));
        if (left >= right || top >= bottom) return;
        const deltaX = end.x - start.x;
        const deltaY = end.y - start.y;
        const lengthSquared = deltaX * deltaX + deltaY * deltaY;
        const radiusSquared = radius * radius;
        for (let tileTop = Math.floor(top / TILE_SIZE) * TILE_SIZE; tileTop < bottom; tileTop += TILE_SIZE) {
            for (let tileLeft = Math.floor(left / TILE_SIZE) * TILE_SIZE; tileLeft < right; tileLeft += TILE_SIZE) {
                const tile = this.#tile(tileLeft / TILE_SIZE, tileTop / TILE_SIZE);
                const tileRight = Math.min(right, tileLeft + TILE_SIZE);
                const tileBottom = Math.min(bottom, tileTop + TILE_SIZE);
                let changed = false;
                for (let pixelY = Math.max(top, tileTop); pixelY < tileBottom; pixelY += 1) {
                    const offsetY = pixelY + 0.5 - start.y;
                    for (let pixelX = Math.max(left, tileLeft); pixelX < tileRight; pixelX += 1) {
                        const offsetX = pixelX + 0.5 - start.x;
                        const fraction = lengthSquared > 0 ? clampNumber((offsetX * deltaX + offsetY * deltaY) / lengthSquared, 0, 1) : 0;
                        const distanceX = offsetX - fraction * deltaX;
                        const distanceY = offsetY - fraction * deltaY;
                        const distanceSquared = distanceX * distanceX + distanceY * distanceY;
                        if (distanceSquared >= radiusSquared) continue;
                        const pixel = ((pixelY - tileTop) * tile.overlay.width + pixelX - tileLeft) * 4;
                        if (visit(tile, pixel, distanceSquared / radiusSquared)) changed = true;
                    }
                }
                if (changed) this.#dirty.add(tile);
            }
        }
    }

    #sweep(start: DrawingPoint, end: DrawingPoint): void {
        const opacity = Math.min(1, this.#radius * 2);
        this.#visitPixels(start, end, this.#outer, (tile, pixel, distance) => {
            const coverage = smooth(Math.min(1, (this.#outer * (1 - Math.sqrt(distance))) / this.#feather)) * opacity;
            const alpha = pixel + 3;
            const previous = tile.overlay.data[alpha] ?? 0;
            const next = Math.round(coverage * 255);
            if (next <= previous) return false;
            tile.overlay.data[alpha] = next;
            return true;
        });
    }

    #deposit(point: DrawingPoint, color: BrushColor): void {
        const delta: BrushColor = [color[0] - this.#selected[0], color[1] - this.#selected[1], color[2] - this.#selected[2]];
        const carriesPigment = delta.some((channel) => channel !== 0);
        this.#visitPixels(point, point, this.#pigmentRadius, (tile, pixel, distance) => {
            const weight = (1 - distance) ** 2;
            const pixelIndex = pixel / 4;
            tile.weights[pixelIndex] = (tile.weights[pixelIndex] ?? 0) + weight;
            const offset = pixelIndex * 3;
            if (carriesPigment) {
                const carried = (tile.carried ??= new Float32Array(tile.weights.length * 3));
                for (const channel of PIGMENT_CHANNELS) carried[offset + channel] = (carried[offset + channel] ?? 0) + delta[channel] * weight;
            }
            return tile.carried !== null && (tile.overlay.data[pixel + 3] ?? 0) > 0;
        });
    }

    #flushTile(tile: BrushTile): void {
        const { data } = tile.overlay;
        const { localPigment, carried, weights } = tile;
        for (let pixel = 0; pixel < data.length; pixel += 4) {
            if (!data[pixel + 3]) continue;
            const pixelIndex = pixel / 4;
            const weight = weights[pixelIndex] ?? 0;
            const alpha = (localPigment?.[pixel + 3] ?? 0) / 255;
            for (const channel of PIGMENT_CHANNELS) {
                const selected = this.#selected[channel];
                const color = carried && weight > 0 ? selected + (carried[pixelIndex * 3 + channel] ?? 0) / weight : selected;
                data[pixel + channel] = localPigment && alpha > 0 ? interpolate(color, mixPigment(selected, localPigment[pixel + channel] ?? 0), alpha) : color;
            }
        }
        this.#overlay.putImageData(tile.overlay, tile.left, tile.top);
    }
}

export { BrushProjection, isBrushStroke };
export type { BrushStroke };
