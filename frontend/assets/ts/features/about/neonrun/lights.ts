/* SoAI - Car lighting, reflected street lamps, thrust and contact sparks [frontend/assets/ts/features/about/neonrun/lights.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { horizonShare } from '@features/about/neonrun/canvas.ts';
import { type Driver, midnight } from '@features/about/neonrun/course.ts';

type ColorStops = [number, string][];
interface Exhaust {
    color: string;
    reflection: string;
    stops: ColorStops;
    core: ColorStops;
}

export function createLighting(brush: CanvasRenderingContext2D): (driver: Driver, reduced: boolean, city: HTMLCanvasElement, yaw: number) => void {
    const glass = new Path2D('M117 45 Q122 25 135 20 C168 10 232 10 265 20 Q278 25 283 45 Q284 54 257 54 L143 54 Q116 54 117 45Z');
    const plume = new Path2D('M-7 0 Q0 -6 7 0 C8 17 14 21 6 55 L6 38 Q2 59 3 81 L-1 67 L-4 100 Q-4 70 -9 48 L-5 53 C-12 30 -9 12 -7 0Z');
    const core = new Path2D('M-6 0 Q0 -5 6 0 C7 14 1 32 2 50 L-1 37 L-3 62 Q-2 31 -6 20Z');
    const outlets = [119, 140];
    const tips = new Path2D();
    for (const center of outlets) {
        tips.moveTo(center + 8.4, 172);
        tips.ellipse(center, 172, 8.4, 7.3, 0, 0, Math.PI * 2);
    }
    const lamps = new Path2D('M74 80C80 85 92 86 104 89M68 88C76 95 94 96 112 99M78 101C85 106 103 106 119 108');
    const centerLamp = new Path2D('M175 49Q200 47 225 49');

    const chrome: ColorStops = [
        [0, '#fff'],
        [0.55, '#727e96'],
        [0.82, '#e6f4ff'],
        [1, '#394460']
    ];
    const whiteCore: ColorStops = [
        [0, '#fff'],
        [0.42, '#edffff'],
        [1, '#85faff00']
    ];
    const amberCore: ColorStops = [
        [0, '#fff'],
        [0.42, '#fff5b4'],
        [1, '#ffe77800']
    ];
    function flame(color: string, tip: string, core: ColorStops, reflection: string): Exhaust {
        return {
            color,
            reflection,
            stops: [
                [0, '#ebffff'],
                [0.2, color],
                [0.56, color + '91'],
                [1, tip + '00']
            ],
            core
        };
    }
    const normalFlame = flame('#2991ff', '#752dff', whiteCore, '#514cff85');
    const boostFlame = flame('#2afff3', '#752dff', whiteCore, '#514cff85');
    const goldFlame = flame('#ffb324', '#ff5600', amberCore, '#ff680085');
    const solarFlame = flame('#ffe872', '#ff9500', amberCore, '#ff9700aa');
    const arch = new Path2D('M45 125 Q48 164 59 173 Q64 177 81 178 Q99 146 117 147');
    const archLip = new Path2D('M45 130 Q49 117 64 115 M53 157 Q66 148 85 145');
    const gradients = new WeakMap<ColorStops, CanvasGradient>();
    const glows = new Map<string, CanvasGradient>();
    return (driver, reduced, city, yaw) => {
        const scale = brush.canvas.width / 600;
        brush.setTransform(scale, 0, 0, brush.canvas.height / 320, 100 * scale, 0);
        brush.clearRect(-100, 0, 600, 320);
        brush.lineCap = 'round';
        function gradient(stops: ColorStops, top: number, bottom: number): CanvasGradient {
            let fill = gradients.get(stops);
            if (!fill) {
                fill = brush.createLinearGradient(0, top, 0, bottom);
                for (const [at, color] of stops) fill.addColorStop(at, color);
                gradients.set(stops, fill);
            }
            return fill;
        }
        function glow(left: number, top: number, width: number, height: number, color: string): void {
            let light = glows.get(color);
            if (!light) {
                light = brush.createRadialGradient(0, 0, 0, 0, 0, 1);
                light.addColorStop(0, color);
                light.addColorStop(1, color.slice(0, 7) + '00');
                glows.set(color, light);
            }
            brush.save();
            brush.transform(1, 0, 0, 1, left, top);
            brush.scale(width, height);
            brush.fillStyle = light;
            brush.fillRect(-1, -1, 2, 2);
            brush.restore();
        }
        function brakeLamp(path: Path2D, width: number, coreWidth: number): void {
            brush.strokeStyle = '#ff1425';
            brush.lineWidth = width;
            brush.stroke(path);
            brush.strokeStyle = '#fff1cb';
            brush.lineWidth = coreWidth;
            brush.stroke(path);
        }
        const night = driver.route === midnight;
        const boost = driver.bonus > 0;
        const exhaust = night ? (boost ? solarFlame : goldFlame) : boost ? boostFlame : normalFlame;
        const time = reduced ? 0 : driver.elapsed;
        const travel = reduced ? 0 : driver.distance;
        const brake = driver.stop;
        brush.save();
        brush.clip(glass);
        const shift = driver.offset * 17 + yaw * 8;
        for (const side of [-1, 1]) {
            const drift = Math.sin(travel * 0.027 + side) * 15 - shift;
            const sourceWidth = city.width * 0.26;
            const sourceLeft = side < 0 ? 0 : city.width - sourceWidth;
            brush.save();
            brush.globalAlpha = 0.34;
            brush.transform(1, 0, side * 0.33, 1, -side * 10, 0);
            brush.drawImage(city, sourceLeft, 0, sourceWidth, city.height * horizonShare, (side < 0 ? 85 : 214) + drift, 5, 101, 60);
            brush.restore();
            const sweep = (travel / 35 + side * 0.13 + 1) % 1;
            const color = night ? '#ffc455' : side === -1 ? '#52eaff' : '#ff498d';
            const center = 200 + side * (92 - 66 * sweep) - shift;
            brush.save();
            brush.globalAlpha = Math.sin(sweep * Math.PI) * 0.82;
            brush.transform(1, 0, 0, 1, center, 32);
            brush.rotate(-side * 0.38);
            glow(0, -8, 24, 49, color + '9c');
            glow(1, -5, 4, 36, color);
            glow(-6, 5, 1.3, 36, '#efffff');
            brush.restore();
        }
        glow(200 - shift, 38, 64, 96, '#090e1cf5');
        glow(200 - shift, 17, 76, 15, night ? '#ffbf449e' : boost ? '#aafcff9e' : '#ff89984a');
        if (brake > 0.01) {
            brush.globalAlpha = brake;
            glow(200, 49, 48, 12, '#ff0024');
            brakeLamp(centerLamp, 4, 1.5);
        }
        brush.restore();
        for (const side of [-1, 1]) {
            brush.save();
            if (side === 1) brush.transform(-1, 0, 0, 1, 400, 0);
            if (night) {
                glow(61, 155, 40, 52, '#ffa60096');
                brush.strokeStyle = '#ffae1c';
                brush.lineWidth = 3;
                brush.stroke(arch);
                brush.strokeStyle = '#fff7be';
                brush.lineWidth = 1.35;
                brush.stroke(arch);
                brush.stroke(archLip);
            }
            brush.fillStyle = '#070612';
            brush.fill(tips);
            brush.lineWidth = 2.6;
            brush.strokeStyle = gradient(chrome, 164, 181);
            brush.stroke(tips);
            if (brake > 0.01) {
                brush.globalAlpha = brake;
                glow(91, 95, 58, 35, '#ff001899');
                glow(91, 116, 35, 7, '#ff284468');
                brakeLamp(lamps, 6.4, 2.8);
                glow(88, 209, 71, 82, '#ff0937df');
                glow(90, 201, 87, 9, '#ff3725bd');
            }
            if (driver.thrust > 0.02 && brake < 0.1) {
                brush.globalAlpha = driver.thrust;
                const size = (boost ? 108 : 66) * Math.sqrt(driver.thrust);
                const { color, stops, reflection } = exhaust;
                glow(129, 191, 48, size * 0.68, color + 'a6');
                glow(129, 177 + size * 0.7, 67, size * 0.55, reflection);
                for (const center of outlets) {
                    const phase = time * 34 + side * center;
                    const pulse = Math.sin(phase) + 0.6 * Math.sin(phase * 1.83);
                    const length = size * (1 + 0.14 * pulse);
                    const drift = side * yaw * 0.16 * length + Math.sin(phase * 0.76) * 4;
                    brush.save();
                    brush.transform(1, 0, drift / 100, length / 100, center, 172);
                    glow(0, 39, 15, 51, color + '88');
                    brush.fillStyle = gradient(stops, 0, 100);
                    brush.fill(plume);
                    brush.scale(1 - 0.12 * pulse, 1 - 0.12 * pulse + 0.12 * Math.cos(phase));
                    brush.fillStyle = gradient(exhaust.core, 0, 62);
                    brush.fill(core);
                    brush.restore();
                    glow(center, 174, 10, 12, boost ? '#ff3e37' : night ? '#fff5b4' : '#efffff');
                }
            }
            brush.restore();
        }
        const spark = Math.max(driver.impact * 2, driver.contact ? Math.min(0.6, driver.speed / 55) : 0);
        if (!spark) return;
        const side = driver.side;
        const origin = 200 + side * 158;
        glow(origin, 147, 51, 61, '#ff7b13cc');
        if (reduced) return;
        for (let index = 0; index < 30; index++) {
            const age = (time * (2.5 + (index % 4)) + index * 0.618) % 1;
            const reach = (65 + (index % 7) * 14) * spark;
            const rise = reach * (Math.sin(index * 32) - 0.48);
            const spread = side * reach * (0.52 + Math.cos(index * 6.8));
            brush.globalAlpha = (1 - age) * Math.min(1, spark * 3);
            const depth = (phase: number): number => 147 + phase * rise + 100 * phase * phase;
            const tip = age + 0.105;
            brush.strokeStyle = index % 2 ? '#ff9b24' : '#fff4c2';
            brush.lineWidth = (index % 3) + 1;
            brush.beginPath();
            brush.moveTo(origin + spread * age, depth(age));
            brush.lineTo(origin + spread * tip, depth(tip));
            brush.stroke();
        }
        brush.globalAlpha = 1;
    };
}
