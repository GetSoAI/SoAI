/* SoAI - Shared models glass material [frontend/assets/ts/core/models/requestdistributionglass/glassMaterial.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { darkenHexColor, lightenHexColor } from '@core/models/requestDistributionColors.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { clipPathDef, rimEllipse, rimPath, vectorOverlayMarkup, formatVectorNumber } from '@core/ui/icons/requestDistributionVectorMarkup.ts';

interface GlassFaceMarkupOptions {
    background: string;
    clipPath: string;
    className: string | null;
}

interface GlassLightPoint {
    x: number;
    y: number;
}

interface GroundShadowOptions {
    centerX: number;
    centerY: number;
    radiusX: number;
    radiusY: number;
}

const FACE_CLASS = 'distribution-chart-3d__face';
const GROUND_CLASS = 'distribution-chart-3d__ground';
const FACE_BODY_OPACITY = 92;
const FACE_DEPTH_OPACITY = 95;
const HUE_PRESENCE_BOOST = 34;
const LIGHT_POINT: Readonly<GlassLightPoint> = { x: -0.3, y: -0.45 };
const SOFT_SPECULAR_PERCENT = 30;
const CAP_LIGHT_REACH = 1.15;
const CAP_SPECULAR_REACH = 0.62;
const CAP_DEFAULT_SHADE = 0.9;

let glassClipSequence = 0;

const nextGlassClipId = (prefix: string): string => {
    glassClipSequence += 1;
    return `rd-${prefix}-${glassClipSequence.toString()}`;
};

const translucent = (color: string, opacityPercent: number): string => `color-mix(in srgb, ${color} ${formatVectorNumber(opacityPercent)}%, transparent)`;

const clampPercent = (value: number): number => Math.max(0, Math.min(96, value));

const glassTint = (hex: string, presencePercent: number, opacityPercent: number): string => translucent(`color-mix(in srgb, ${hex} ${formatVectorNumber(clampPercent(presencePercent + HUE_PRESENCE_BOOST))}%, var(--glass-surface-strong))`, opacityPercent);

const bodyTint = (hex: string, presencePercent: number): string => glassTint(hex, presencePercent, FACE_BODY_OPACITY);
const depthTint = (hex: string, presencePercent: number): string => glassTint(hex, presencePercent, FACE_DEPTH_OPACITY);

const radialSpecular = (centerX: number, centerY: number, radius: number, corePercent: number): string => `radial-gradient(circle ${formatVectorNumber(radius)}px at ${formatVectorNumber(centerX)}px ${formatVectorNumber(centerY)}px, color-mix(in srgb, var(--color-white) ${formatVectorNumber(corePercent)}%, transparent) 0%, transparent 70%)`;

const lightenFace = (hex: string, amount: number): string => lightenHexColor(hex, amount);
const darkenFace = (hex: string, factor: number): string => darkenHexColor(hex, factor);

const composeBackground = (layers: readonly string[]): string => layers.join(', ');

const capFill = (centerX: number, centerY: number, radiusX: number, radiusY: number, base: string, shade = CAP_DEFAULT_SHADE): string => {
    const highlightX = centerX + radiusX * LIGHT_POINT.x;
    const highlightY = centerY + radiusY * LIGHT_POINT.y;
    const reach = Math.max(radiusX, radiusY) * CAP_LIGHT_REACH;
    const body = `radial-gradient(circle ${formatVectorNumber(reach)}px at ${formatVectorNumber(highlightX)}px ${formatVectorNumber(highlightY)}px, ${bodyTint(lightenFace(base, 0.16), 58)} 0%, ${bodyTint(base, 52)} 58%, ${depthTint(darkenFace(base, shade), 64)} 100%)`;
    return composeBackground([radialSpecular(highlightX, highlightY, reach * CAP_SPECULAR_REACH, SOFT_SPECULAR_PERCENT), body]);
};

const cylinderWall = (left: number, right: number, top: number, bottom: number, base: string): string => {
    const wallWidth = right - left;
    const wallHeight = bottom - top;
    const acrossWall = (fraction: number): string => `${formatVectorNumber(left + wallWidth * fraction)}px`;
    const downWall = (fraction: number): string => `${formatVectorNumber(top + wallHeight * fraction)}px`;
    const shading = `linear-gradient(180deg, color-mix(in srgb, var(--color-white) 10%, transparent) ${downWall(0)}, transparent ${downWall(0.4)}, color-mix(in srgb, var(--color-black) 12%, transparent) ${downWall(1)})`;
    const body = `linear-gradient(90deg, ${depthTint(darkenFace(base, 0.7), 84)} ${acrossWall(0)}, ${bodyTint(lightenFace(base, 0.26), 54)} ${acrossWall(0.5 + LIGHT_POINT.x / 2)}, ${bodyTint(base, 52)} ${acrossWall(0.62)}, ${depthTint(darkenFace(base, 0.66), 86)} ${acrossWall(1)})`;
    return composeBackground([shading, body]);
};

const frontArcPath = (centerX: number, centerY: number, radiusX: number, radiusY: number): string => `M ${formatVectorNumber(centerX - radiusX)} ${formatVectorNumber(centerY)} A ${formatVectorNumber(radiusX)} ${formatVectorNumber(radiusY)} 0 0 0 ${formatVectorNumber(centerX + radiusX)} ${formatVectorNumber(centerY)}`;

const cylinderSidePath = (centerX: number, radiusX: number, radiusY: number, topY: number, bottomY: number): string => {
    const leftX = formatVectorNumber(centerX - radiusX);
    const rightX = formatVectorNumber(centerX + radiusX);
    const radii = `${formatVectorNumber(radiusX)} ${formatVectorNumber(radiusY)}`;
    return `M ${leftX} ${formatVectorNumber(topY)} A ${radii} 0 0 0 ${rightX} ${formatVectorNumber(topY)} L ${rightX} ${formatVectorNumber(bottomY)} A ${radii} 0 0 1 ${leftX} ${formatVectorNumber(bottomY)} Z`;
};

const glassFaceMarkup = (options: GlassFaceMarkupOptions): TrustedHtml => {
    const className = options.className === null ? FACE_CLASS : `${FACE_CLASS} ${options.className}`;
    const clip = options.clipPath;
    return uiHtml`<div class="${className}" style="clip-path:${clip};-webkit-clip-path:${clip};background:${options.background}"></div>`;
};

const clipUrl = (id: string): string => `url(#${id})`;

const groundShadowMarkup = (options: GroundShadowOptions): TrustedHtml => {
    const left = formatVectorNumber(options.centerX - options.radiusX);
    const top = formatVectorNumber(options.centerY - options.radiusY);
    const width = formatVectorNumber(options.radiusX * 2);
    const height = formatVectorNumber(options.radiusY * 2);
    return uiHtml`<div class="${GROUND_CLASS}" style="left:${left}px;top:${top}px;width:${width}px;height:${height}px"></div>`;
};

export { bodyTint, capFill, clipPathDef, clipUrl, cylinderSidePath, cylinderWall, darkenFace, depthTint, frontArcPath, glassFaceMarkup, groundShadowMarkup, LIGHT_POINT, lightenFace, nextGlassClipId, rimEllipse, rimPath, vectorOverlayMarkup };
