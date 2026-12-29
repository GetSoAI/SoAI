/* SoAI - Perspective projection of Neon Run's course and gates [frontend/assets/ts/features/about/neonrun/track.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { horizonShare } from '@features/about/neonrun/canvas.ts';
import { type Driver, finish, gateRadius, midnight } from '@features/about/neonrun/course.ts';

interface Projection {
    center: number;
    scale: number;
    level: number;
}
interface RoadColors {
    rails: [string, string];
    streaks: [string, string];
    asphalt: string;
    wall: string;
    haze: [string, string, string];
    flecks: [string, string];
    arrows: string;
    gate: string;
    marker: string;
    trim: string;
    tint: string;
}

const neonRoad: RoadColors = {
    rails: ['#29edff', '#ff1876'],
    streaks: ['#29edff', '#ff57bb'],
    asphalt: '#8c436a',
    wall: '#100c21',
    haze: ['#ffb095d9', '#fc5da13f', '#08072155'],
    flecks: ['#99f6ff59', '#ffb3da59'],
    arrows: '#45ffc89e',
    gate: '#68ffce',
    marker: '#83ffe8',
    trim: '#180d37',
    tint: '#34deff75'
};
const midnightRoad: RoadColors = {
    rails: ['#ffb11d', '#ffe499'],
    streaks: ['#ffb829', '#ffde75'],
    asphalt: '#382313',
    wall: '#09080b',
    haze: ['#ffce67e6', '#e589171f', '#07071188'],
    flecks: ['#ffd68a60', '#ffca6359'],
    arrows: '#ffdc6cbf',
    gate: '#ffb11a',
    marker: '#fff097',
    trim: '#371804',
    tint: '#ffa00069'
};

const foreground = -2.7;
const cameraDepth = 8;
const railTop = 0.69;
const perspective = (distance: number): number => cameraDepth / (cameraDepth + distance);
const textureLength = 32;
const slopes = Array.from({ length: 64 }, (_value, index) => Math.sin(index * 13.4) * 1.12);

export function paintTrack(brush: CanvasRenderingContext2D, asphalt: HTMLCanvasElement, driver: Driver, width: number, height: number, span: number, reduced: boolean, camera: number, yaw: number): void {
    const { gates, arches, bend } = driver.route;
    const palette = driver.route === midnight ? midnightRoad : neonRoad;
    const horizon = height * horizonShare;
    const floor = height * 0.31;
    const size = Math.max(0.65, Math.min(width, height) / 520);
    const step = 3;
    let heading = -yaw * 0.004;
    let displacement = 0;
    function sample(distance: number, offset: number): Projection {
        const scale = perspective(distance);
        return { center: width / 2 + (offset - camera) * span * scale, scale, level: horizon + floor * scale };
    }
    const railForeground = cameraDepth * ((floor * railTop) / (height - horizon) - 1);
    let lastPoint = sample(railForeground, railForeground * heading);
    const points = [lastPoint];
    for (let distance = 0; distance <= 180; distance += step) {
        lastPoint = sample(distance, displacement);
        points.push(lastPoint);
        heading += bend(driver.distance + distance) * 0.0034;
        displacement += heading * step;
    }
    points.push({ center: lastPoint.center, level: horizon, scale: 0 });

    function project(distance: number): Projection {
        const scale = perspective(distance);
        const index = 1 + Math.floor(distance / step);
        const near = points[index];
        const far = points[index + 1];
        if (!near || !far) throw new RangeError('Depth outside projected track');
        const blend = (scale - near.scale) / (far.scale - near.scale);
        const center = near.center + (far.center - near.center) * blend;
        return { center, scale, level: horizon + floor * scale };
    }

    brush.clearRect(0, 0, width, height);
    function edge(side: number, level = 1, reverse = false): void {
        for (let index = 0; index < points.length; index++) {
            const point = points[reverse ? points.length - 1 - index : index];
            if (!point) throw new RangeError('Missing projected track edge');
            brush.lineTo(point.center + point.scale * span * side, horizon + floor * point.scale * level);
        }
    }
    function strip(side: number, opposite: number, level: number): void {
        brush.beginPath();
        edge(side);
        edge(opposite, level, true);
        brush.closePath();
    }
    function line(left: number, top: number, right: number, bottom: number): void {
        brush.beginPath();
        brush.moveTo(left, top);
        brush.lineTo(right, bottom);
    }
    function stroke(color: string, weight: number): void {
        brush.strokeStyle = color;
        brush.lineWidth = Math.max(0.55, weight * size);
        brush.stroke();
    }
    brush.save();
    strip(-1, 1, 1);
    brush.clip();
    brush.fillStyle = palette.asphalt;
    brush.fillRect(0, horizon, width, height - horizon);

    const density = asphalt.height / textureLength;
    let distance = foreground;
    let near = project(foreground);
    while (distance < 150) {
        const source = (((driver.distance + distance) % textureLength) + textureLength) % textureLength;
        const length = Math.min(0.2 / near.scale ** 2, 9, textureLength - source);
        const far = project(distance + length);
        const half = near.scale * span * 1.04;
        brush.drawImage(asphalt, 0, (textureLength - source - length) * density, asphalt.width, length * density, near.center - half, far.level, half * 2, near.level - far.level + 0.65);
        near = far;
        distance += Math.max(0.00001, length);
    }
    const haze = brush.createLinearGradient(0, horizon, 0, horizon + floor);
    haze.addColorStop(0, palette.haze[0]);
    haze.addColorStop(0.24, palette.haze[1]);
    haze.addColorStop(1, palette.haze[2]);
    brush.fillStyle = haze;
    brush.fillRect(0, horizon, width, height - horizon);
    function markings(spacing: number, length: number, weight: number, position: (depth: number) => number, left: string, right = left): void {
        for (let distance = 168 - (driver.distance % spacing); distance >= foreground; distance -= spacing) {
            const start = project(distance);
            const end = project(distance + length);
            const offset = span * position(distance + driver.distance);
            for (const side of [-1, 1]) {
                line(start.center + side * offset * start.scale, start.level, end.center + side * offset * end.scale, end.level);
                stroke(side < 0 ? left : right, start.scale * weight);
            }
        }
    }
    markings(6, 2.7, 1.35, (depth) => 0.55 + Math.sin(depth * 8) * 0.31, palette.flecks[0], palette.flecks[1]);
    markings(8, 3.8, 3.7, () => 1 / 3, '#f6f7ffa8');
    for (const [location, lane] of gates) {
        const distance = location - driver.distance;
        if (distance < 0 || distance > 90) continue;
        for (let offset = 4; offset < 15; offset += 5) {
            if (distance - offset < foreground) continue;
            const start = project(distance - offset);
            const tip = project(distance - offset + 2.6);
            const middle = start.center + lane * span * start.scale;
            const radius = span * start.scale * 0.2;
            line(middle - radius, start.level, tip.center + lane * span * tip.scale, tip.level);
            brush.lineTo(middle + radius, start.level);
            stroke(palette.arrows, start.scale * 6);
        }
    }
    brush.restore();
    for (const side of [-1, 1]) {
        const color = palette.rails[side < 0 ? 0 : 1];
        strip(side, side, railTop);
        brush.fillStyle = palette.wall;
        brush.fill();
        for (const level of [railTop, 0.78, 1]) {
            brush.beginPath();
            edge(side, level);
            stroke(color + '55', 6);
            stroke(color, 2);
            stroke('#ffffff', 0.68);
        }
        for (let distance = 168 - (driver.distance % 12); distance >= -2.65; distance -= 12) {
            const { center, scale, level } = project(distance);
            const base = center + side * span * scale;
            const top = horizon - height * 0.23 * scale;
            const lampLeft = base - side * span * 0.21 * scale;
            const lampTop = top - height * 0.045 * scale;
            line(base, level, base, top);
            brush.lineTo(lampLeft, lampTop);
            stroke('#170e27', 8 * scale);
            line(base, top, lampLeft, lampTop);
            stroke(color, 4 * scale);
            brush.moveTo(base, level);
            brush.lineTo(base, horizon + floor * scale * 0.72);
            stroke('#fff', 1.25 * scale);
            const curve = bend(driver.distance + distance);
            if (side * curve < -0.34 && distance < 60) {
                const radius = scale * size * 20;
                const middle = level - (level - horizon) * 0.63;
                brush.beginPath();
                for (let arrow = 0; arrow < 2; arrow++) {
                    const left = base + side * radius * (0.5 + arrow * 0.8);
                    brush.moveTo(left, middle - radius);
                    brush.lineTo(left - side * radius * 0.68, middle);
                    brush.lineTo(left, middle + radius);
                }
                stroke('#240922', 8 * scale);
                stroke('#ffe98b', 4 * scale);
            }
        }
    }
    for (const [location, lane] of arches) {
        const distance = location - driver.distance;
        if (distance <= foreground || distance > 154) continue;
        const { center, scale, level } = project(distance);
        const end = location === finish;
        const radius = span * scale * (end ? 1 : gateRadius);
        const middle = center + lane * span * scale;
        const top = level - scale * height * 0.56;
        line(middle - radius, level, middle - radius, top + radius * 0.16);
        brush.lineTo(middle - radius * 0.78, top);
        brush.lineTo(middle + radius * 0.78, top);
        brush.lineTo(middle + radius, top + radius * 0.16);
        brush.lineTo(middle + radius, level);
        stroke(palette.trim, scale * 19);
        stroke(end ? '#ffe375' : palette.gate, scale * 10);
        stroke('white', scale * 3);
        if (!end) {
            const marker = Math.max(6, Math.min(14 * size, scale * 85));
            line(middle - marker, top - marker * 2, middle, top - marker);
            brush.lineTo(middle + marker, top - marker * 2);
            stroke('#052137', 6);
            stroke(palette.marker, 3);
        } else {
            for (let tile = 0; tile < 26; tile++) {
                brush.fillStyle = tile % 2 ? '#ffffff' : '#170d27';
                brush.fillRect(middle - radius * 0.78 + tile * radius * 0.06, top - radius * 0.03, radius * 0.06 + 0.5, radius * 0.06);
            }
        }
    }
    if (reduced) return;
    const force = driver.rush;
    if (force > 0.02) {
        const intensity = Math.sqrt(force);
        for (const [index, slope] of slopes.entries()) {
            const phase = (index * 0.618 + driver.distance / 39) % 1;
            const side = index % 2 ? 1 : -1;
            const tail = 0.13 + 0.33 * phase ** 2;
            const tip = tail + (0.08 + 0.17 * phase) * force;
            const thickness = (1 + (index % 4)) * size * phase * force;
            const color = palette.streaks[side < 0 ? 0 : 1];
            brush.globalAlpha = intensity * Math.sin(phase * Math.PI);
            line(width * (0.5 + side * tail), horizon + height * tail * slope, width * (0.5 + side * tip), horizon + height * tip * slope + thickness);
            brush.lineTo(width * (0.5 + side * tip), horizon + height * tip * slope - thickness);
            brush.fillStyle = index % 3 ? color : '#ecffff';
            brush.fill();
            if (index % 3) stroke(color + '55', thickness * 4);
        }
        brush.globalAlpha = 1;
    }
    if (force <= 0.02 && !driver.impact) return;
    const edgeTint = brush.createLinearGradient(0, 0, width, 0);
    for (const side of [-1, 1]) {
        const edge = side === -1 ? 0 : 1;
        edgeTint.addColorStop(edge, driver.impact && driver.side === side ? '#ff6029bc' : palette.tint);
        edgeTint.addColorStop(edge - side * 0.16, '#00cbff00');
    }
    brush.globalAlpha = Math.max(driver.impact * 2, force);
    brush.fillStyle = edgeTint;
    brush.fillRect(0, 0, width, height);
    brush.globalAlpha = 1;
}
