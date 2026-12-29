/* SoAI - Neon Run city, sunset, eclipse and reflections [frontend/assets/ts/features/about/neonrun/skyline.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { canvasBrush, horizonShare } from '@features/about/neonrun/canvas.ts';
import { paintBoulevard } from '@features/about/neonrun/boulevard.ts';

const circle = Math.PI * 2;
interface SkylineColors {
    sky: [string, string, string, string];
    shadow: [string, string, string];
    face: [string, string, string];
    rim: string;
    ink: string;
    lights: [string, string];
    windows: [string, string];
    haze: string;
    glow: string;
}
const gold: SkylineColors = {
    sky: ['#03050d', '#120f16', '#74401c', '#ffb631'],
    shadow: ['#442518', '#170f10', '#04050b'],
    face: ['#603516', '#291914', '#1a1213'],
    rim: '#38241b',
    ink: '#110e12',
    lights: ['#ffbd50', '#ffbd50'],
    windows: ['#ffde87', '#ffb13e66'],
    haze: '#ffb40bcc',
    glow: '#ff6a0000'
};
const neon: SkylineColors = {
    sky: ['#100825', '#9a155c', '#ff5269', '#b147b4'],
    shadow: ['#954678', '#362251', '#070919'],
    face: ['#c36e9a', '#63336a', '#241331'],
    rim: '#633567',
    ink: '#10112c',
    lights: ['#27eaff', '#ff2883'],
    windows: ['#ffe6b4', '#fc8fbc88'],
    haze: '#ff9796bd',
    glow: '#ff235600'
};

export function paintSky(canvas: HTMLCanvasElement, width: number, sceneHeight: number, night: boolean, random: () => number): void {
    const palette = night ? gold : neon;
    const height = sceneHeight * horizonShare;
    const ratio = Math.min(1.6, Math.sqrt(1250000 / (width * sceneHeight)));
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(sceneHeight * ratio);
    const brush = canvasBrush(canvas);
    brush.scale(ratio, ratio);
    function disk(radius: number, color: string | CanvasGradient): void {
        brush.beginPath();
        brush.arc(0, 0, radius, 0, circle);
        brush.fillStyle = color;
        brush.fill();
    }
    function radiance(radius: number, stops: [number, string][]): void {
        const glow = brush.createRadialGradient(0, 0, 0, 0, 0, radius);
        for (const [position, color] of stops) glow.addColorStop(position, color);
        disk(radius, glow);
    }

    function sunset(): void {
        radiance(2.35, [
            [0, '#ff7042'],
            [0.42, '#fa184b77'],
            [0.7, '#c3136177'],
            [1, '#63096700']
        ]);
        for (let cloud = 0; cloud < 18; cloud++) {
            brush.save();
            const side = cloud % 2 ? 1 : -1;
            brush.scale(side, 1);
            brush.transform(1, 0, 0, 1, 0.8 + random() * 1.25, 0.6 - random() * 1.51);
            brush.rotate(-0.16 - random() * 0.27);
            brush.scale(0.3 + random() * 0.73, 0.045 + random() * 0.071);
            radiance(1, [
                [0, '#ff553dc7'],
                [0.46, '#ff146f76'],
                [1, '#ff126a00']
            ]);
            let level = 0;
            for (let filament = 0; filament < 30; filament++) {
                level = level * 0.78 + (random() - 0.5) * 0.49;
                const left = filament / 15 - 1;
                brush.fillStyle = filament % 4 ? '#ff506247' : '#ffba6f6b';
                brush.beginPath();
                brush.moveTo(left, level);
                brush.lineTo(left + 0.36 * random(), level - 0.18);
                brush.lineTo(left + 0.1, level + random() * 0.2);
                brush.fill();
            }
            brush.restore();
        }
        brush.save();
        brush.beginPath();
        brush.arc(0, 0, 1, 0, circle);
        brush.clip();
        const disc = brush.createLinearGradient(0, -1, 0, 1);
        disc.addColorStop(0, '#f70081');
        disc.addColorStop(0.21, '#ff145d');
        disc.addColorStop(0.5, '#ff8b29');
        disc.addColorStop(0.72, '#ff774c');
        disc.addColorStop(1, '#ff7eb100');
        brush.fillStyle = disc;
        brush.fillRect(-1, -1, 2, 1);
        for (let band = 0; band < 10; band++) {
            brush.globalAlpha = 1 - band * 0.087;
            brush.fillRect(-1, 0.018 + band * 0.1, 2, 0.081 - band * 0.0065);
        }
        brush.restore();
    }

    function eclipse(): void {
        radiance(3.2, [
            [0, '#ffac29'],
            [0.31, '#ff8b0b'],
            [0.49, '#ce651337'],
            [1, '#c1490300']
        ]);
        for (let ray = 0; ray < 900; ray++) {
            brush.rotate(circle / 900);
            brush.fillStyle = ray % 4 ? '#ffcd6222' : '#fffabb33';
            brush.fillRect(-0.003, 1, 0.006, 0.02 + random() ** 4 * 0.43);
        }
        for (const orbit of [1.32, 1.43, 1.46, 1.96, 2.52]) {
            brush.beginPath();
            brush.arc(0, 0, orbit, 0, circle);
            brush.strokeStyle = '#ffcf8052';
            brush.lineWidth = 0.008;
            brush.stroke();
        }
        for (let tick = 0; tick < 120; tick++) {
            brush.rotate(circle / 120);
            brush.fillStyle = tick % 5 ? '#ffcf7573' : '#fff0aa';
            brush.fillRect(-0.006, 1.34, 0.012, tick % 5 ? 0.026 : 0.072);
        }
        radiance(1.32, [
            [0, '#fff'],
            [0.76, '#fffde0'],
            [0.79, '#ffd13c'],
            [1, '#ff880000']
        ]);
        disk(1, '#090810');
        radiance(1, [
            [0, '#100d1200'],
            [0.94, '#3b1b1155'],
            [1, '#ff9220aa']
        ]);
        brush.translate(0.76, -0.65);
        radiance(0.48, [
            [0, '#fff'],
            [0.13, '#fff9ba'],
            [0.5, '#ffb32377'],
            [1, '#ff871500']
        ]);
        brush.fillStyle = '#ffedb9';
        brush.fillRect(-0.65, -0.005, 1.3, 0.01);
        brush.fillRect(-0.008, -0.25, 0.016, 0.5);
    }

    const sky = brush.createLinearGradient(0, 0, 0, height);
    sky.addColorStop(0, palette.sky[0]);
    sky.addColorStop(0.52, palette.sky[1]);
    sky.addColorStop(0.84, palette.sky[2]);
    sky.addColorStop(1, palette.sky[3]);
    brush.fillStyle = sky;
    brush.fillRect(0, 0, width, height);
    for (let star = 0; star < width * 0.55; star++) {
        const size = 0.35 + random() ** 6 * 1.6;
        brush.fillStyle = star % 4 ? '#ffe9b680' : '#fffad9';
        brush.fillRect(random() * width, random() * height, size, size);
    }

    const radius = night ? Math.min(height * 0.26, width * 0.145) : Math.min(height * 0.482, width * 0.265);
    brush.save();
    brush.translate(width / 2, height * (night ? 0.58 : 0.49));
    brush.scale(radius, radius);
    if (night) eclipse();
    else sunset();
    brush.restore();

    function tower(left: number, breadth: number, rise: number, layer: 0 | 1 | 2, accent: string): void {
        const top = height - rise;
        const edge = left + breadth * 0.73;
        const wall = brush.createLinearGradient(left, 0, left + breadth, 0);
        wall.addColorStop(0, palette.shadow[layer]);
        wall.addColorStop(0.33, '#080810');
        wall.addColorStop(0.35, palette.rim);
        wall.addColorStop(0.45, palette.ink);
        wall.addColorStop(1, palette.face[layer]);
        brush.fillStyle = wall;
        if (layer > 0) {
            brush.fillRect(left + breadth * 0.16, top - rise * 0.035, breadth * 0.76, rise * 0.05);
            brush.fillRect(left + breadth * 0.34, top - rise * 0.058, breadth * 0.46, rise * 0.04);
        }
        brush.fillRect(left, top, breadth, rise);
        brush.fillStyle = '#01020b80';
        brush.fillRect(left, top, breadth * 0.34, rise);
        brush.fillStyle = layer === 2 ? accent : accent + '7a';
        brush.fillRect(left + breadth - 1.4, top, 1.4, rise);
        brush.fillRect(left, top, breadth, 1);
        brush.fillRect(edge, top - rise * 0.11, 0.8, rise * 0.11);
        brush.fillStyle = '#fff7c8';
        brush.fillRect(edge - 0.6, top - rise * 0.11, 1.8, 1.8);
        const spacing = Math.max(2.2, breadth / 18);
        for (let row = top + 4; row < height; row += spacing * 1.4) {
            for (let column = left + 2; column < left + breadth - 2; column += spacing) {
                if (random() < 0.53) continue;
                brush.fillStyle = random() < 0.22 ? palette.windows[0] : palette.windows[1];
                brush.fillRect(column, row, spacing * 0.52, spacing * (layer === 2 ? 0.82 : 0.55));
            }
        }
        if (layer === 2) {
            for (const position of [0.11, 0.18, 0.84, 0.9]) {
                brush.fillStyle = position > 0.5 ? accent : accent + '65';
                brush.fillRect(left + breadth * position, top, 1.2, rise * 0.83);
            }
            brush.fillStyle = '#ffdb75';
            brush.fillRect(edge - 1, top + rise * 0.12, 2, rise * 0.3);
        }
    }
    brush.save();
    brush.beginPath();
    brush.rect(0, 0, width, height);
    brush.clip();
    for (const side of [-1, 1]) {
        brush.save();
        if (side === 1) brush.transform(-1, 0, 0, 1, width, 0);
        const accent = palette.lights[side < 0 ? 0 : 1];
        const layers: (0 | 1 | 2)[] = night ? [0, 1, 2] : [0, 1];
        for (const layer of layers) {
            let distance = 0.02 + layer * 0.045;
            while (distance < 0.55) {
                const breadth = Math.max(6, width * (0.014 + layer * (night ? 0.026 : 0.016)) * (0.5 + random()));
                const rise = height * distance * (0.53 + random() * 1.25 + layer * 0.37);
                tower(width * (0.5 - distance) - breadth, breadth, rise, layer, accent);
                distance += (breadth / width) * 0.88;
            }
        }
        if (!night) {
            const spire = side < 0 ? 0.27 : 0.238;
            tower(width * spire, width * 0.029, height * (side < 0 ? 0.69 : 0.79), 1, '#ff988d');
            tower(width * 0.173, width * 0.061, height * 0.94, 1, '#ffa69a');
            brush.fillStyle = '#1b1229';
            brush.fillRect(width * 0.12, height * 0.39, width * (spire - 0.12), height * 0.017);
            brush.fillStyle = '#ff84a9';
            brush.fillRect(width * 0.12, height * 0.39, width * (spire - 0.12), 0.65);
            paintBoulevard(brush, width, height, side, accent, random);
        }
        brush.restore();
    }
    brush.restore();
    brush.save();
    brush.translate(width / 2, height);
    brush.scale(1, 0.32);
    radiance(width * 0.23, [
        [0, '#fff6b8'],
        [0.16, palette.haze],
        [1, palette.glow]
    ]);
    brush.restore();

    brush.save();
    brush.translate(0, height * 2);
    brush.scale(1, -1);
    brush.drawImage(canvas, 0, 0, canvas.width, canvas.height * horizonShare, 0, 0, width, height);
    brush.restore();
    const reflection = brush.createLinearGradient(0, height, 0, sceneHeight);
    reflection.addColorStop(0, night ? '#09071100' : '#18052600');
    reflection.addColorStop(0.2, night ? '#090711cf' : '#100522bc');
    reflection.addColorStop(1, '#03040afe');
    brush.fillStyle = reflection;
    brush.fillRect(0, height, width, sceneHeight - height);
}
