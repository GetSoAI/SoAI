/* SoAI - Responsive scene and camera for Neon Run [frontend/assets/ts/features/about/neonrun/scene.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { resolveCanvasRenderPixelRatio } from '@core/layout/canvasGeometry.ts';
import { measureElementLayoutDimensions } from '@core/layout/elementGeometry.ts';
import { createAsphalt } from '@features/about/neonrun/asphalt.ts';
import { canvasBrush, seededRandom } from '@features/about/neonrun/canvas.ts';
import { type Driver, finish, midnight, railLimit } from '@features/about/neonrun/course.ts';
import { createLighting } from '@features/about/neonrun/lights.ts';
import { paintSky } from '@features/about/neonrun/skyline.ts';
import { paintTrack } from '@features/about/neonrun/track.ts';

export function createScene(find: (selector: string) => HTMLElement, signal: AbortSignal, redraw: () => void): (driver: Driver, reduced: boolean) => void {
    const canvas = find('.neon-road');
    const overlay = find('.neon-lights');
    const city = find('.neon-city');
    if (!(canvas instanceof HTMLCanvasElement && overlay instanceof HTMLCanvasElement && city instanceof HTMLCanvasElement)) throw new Error('Neon Run canvases missing');
    const brush = canvasBrush(canvas);
    const paintLights = createLighting(canvasBrush(overlay));
    const car = find('.neon-car');
    const progress = find('.neon-course i');
    let width = 0;
    let height = 0;
    let span = 0;
    let steeringShare = 0;
    let renderedRoute: Driver['route'] | undefined;
    let asphalt: HTMLCanvasElement | undefined;
    let skyDirty = true;

    const paint = (driver: Driver, reduced: boolean): void => {
        if (!width) return;
        const { route } = driver;
        const night = route === midnight;
        if (route !== renderedRoute || skyDirty) {
            paintSky(city, width * 1.08, height, night, seededRandom(193));
            skyDirty = false;
        }
        if (!asphalt || route !== renderedRoute) {
            asphalt = createAsphalt(night, seededRandom(413));
            renderedRoute = route;
        }
        const zoom = reduced ? 1 : 1 - 0.158 * driver.rush;
        const roadWidth = span * zoom;
        const travel = driver.offset * steeringShare;
        const camera = driver.offset - travel;
        const yaw = reduced ? 0 : Math.max(-1, Math.min(1, driver.lateral / (2 * driver.route.pace)));
        paintTrack(brush, asphalt, driver, width, height, roadWidth, reduced, camera, yaw);
        paintLights(driver, reduced, city, yaw);
        const kick = reduced ? 0 : driver.side * driver.impact * Math.sin(driver.impact * 44);
        const shift = travel * roadWidth + kick * 9;
        const pitch = reduced ? 0 : driver.thrust * 2 - driver.stop * 3;
        const pan = reduced ? 0 : camera * 2 + driver.route.bend(driver.distance) * 1.6 + yaw * 0.85;
        dom.setStyle(city, 'transform', `translateX(${-pan}%) scale(${1 + (zoom - 0.84) * 0.49})`);
        const turn = Math.abs(yaw) < 0.01 ? '' : ` perspective(${span * 1.65}px) rotateZ(${-0.65 * yaw}deg) rotateY(${-5 * yaw}deg)`;
        dom.setStyle(car, 'transform', `translate(${shift}px,${pitch}px) scale(${zoom})` + turn);
        dom.setStyle(progress, 'transform', 'scaleX(' + Math.min(1, driver.distance / finish) + ')');
    };
    const resize = (): void => {
        const size = measureElementLayoutDimensions(canvas);
        if (!size.width || !size.height || signal.aborted) return;
        width = size.width;
        height = size.height;
        const carWidth = measureElementLayoutDimensions(car).width;
        const pixelRatio = resolveCanvasRenderPixelRatio(canvas);
        span = carWidth * 1.72;
        const space = (width - carWidth) / 2 - 6;
        steeringShare = Math.min(0.3, Math.max(0, space) / (span * railLimit));
        const ratio = Math.min(1.5, pixelRatio, Math.sqrt(565000 / (width * height)));
        canvas.width = Math.round(width * ratio);
        canvas.height = Math.round(height * ratio);
        brush.setTransform(ratio, 0, 0, ratio, 0, 0);
        const scale = Math.min(1, (carWidth * pixelRatio) / 400);
        overlay.width = Math.round(600 * scale);
        overlay.height = Math.round(320 * scale);
        skyDirty = true;
        redraw();
    };

    const observer = new ResizeObserver(resize);
    observer.observe(canvas);
    signal.addEventListener(
        'abort',
        () => {
            observer.disconnect();
            for (const surface of [canvas, overlay, city]) {
                surface.width = 1;
                surface.height = 1;
            }
            asphalt = undefined;
        },
        { once: true }
    );
    return paint;
}
