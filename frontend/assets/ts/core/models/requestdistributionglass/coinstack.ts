/* SoAI - Shared models coinstack [frontend/assets/ts/core/models/requestdistributionglass/coinstack.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { RequestDistributionEntry } from '@core/models/requestDistribution.ts';
import { resolveRequestDistributionColor, toSurfaceColor } from '@core/models/requestDistributionColors.ts';
import { capFill, clipPathDef, clipUrl, cylinderSidePath, cylinderWall, frontArcPath, glassFaceMarkup, groundShadowMarkup, nextGlassClipId, rimEllipse, rimPath } from '@core/models/requestdistributionglass/glassMaterial.ts';
import type { RequestDistributionGlassInput, RequestDistributionGlassParts } from '@core/models/requestdistributionglass/glassParts.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiHtml } from '@core/security/uiHtml.ts';
import { formatVectorNumber } from '@core/ui/icons/requestDistributionVectorMarkup.ts';

interface CoinPileGeometry {
    centerX: number;
    radiusX: number;
    radiusY: number;
    pileTopY: number;
    pileBaseY: number;
    pileHeight: number;
}

interface CoinBand {
    color: string;
    bottomY: number;
    topY: number;
}

const COIN_PADDING_TOP = 14;
const COIN_PADDING_BOTTOM = 14;
const COIN_PADDING_SIDE = 18;
const COIN_RADIUS_RATIO = 0.32;
const COIN_TILT_RATIO = 0.42;
const COIN_MIN_RADIUS_X = 28;
const COIN_MAX_RADIUS_X = 78;
const COIN_SEAM_LIP_OFFSET = 1.2;

const computeCoinPileGeometry = (width: number, height: number): CoinPileGeometry | null => {
    const usableWidth = width - COIN_PADDING_SIDE * 2;
    const usableHeight = height - COIN_PADDING_TOP - COIN_PADDING_BOTTOM;
    if (usableWidth <= 0 || usableHeight <= 0) {
        return null;
    }
    const radiusX = Math.max(COIN_MIN_RADIUS_X, Math.min(COIN_MAX_RADIUS_X, Math.min(usableWidth * COIN_RADIUS_RATIO, usableWidth / 2)));
    const radiusY = radiusX * COIN_TILT_RATIO;
    const pileHeight = usableHeight - radiusY * 2;
    if (pileHeight <= radiusY) {
        return null;
    }
    const pileTopY = COIN_PADDING_TOP + radiusY;
    return { centerX: width / 2, radiusX, radiusY, pileTopY, pileBaseY: pileTopY + pileHeight, pileHeight };
};

const buildCoinBands = (entries: readonly RequestDistributionEntry[], colors: readonly string[], geometry: CoinPileGeometry): CoinBand[] => {
    const totalValue = entries.reduce((sum, entry) => sum + entry.value, 0);
    if (totalValue <= 0) {
        return [];
    }
    const bands: CoinBand[] = [];
    let cursorY = geometry.pileBaseY;
    for (const entry of entries) {
        const bandHeight = (entry.value / totalValue) * geometry.pileHeight;
        const resolvedColor = resolveRequestDistributionColor(colors, entry.swatchIndex, entry.swatchColor);
        if (!resolvedColor) {
            throw new Error('Request distribution chart color palette is missing an entry');
        }
        bands.push({ color: toSurfaceColor(resolvedColor), bottomY: cursorY, topY: cursorY - bandHeight });
        cursorY -= bandHeight;
    }
    return bands;
};

const buildBandSide = (geometry: CoinPileGeometry, band: CoinBand): { def: TrustedHtml; body: TrustedHtml } => {
    const id = nextGlassClipId('coin');
    const def = clipPathDef(id, uiHtml`<path d="${cylinderSidePath(geometry.centerX, geometry.radiusX, geometry.radiusY, band.topY, band.bottomY)}" />`);
    const background = cylinderWall(geometry.centerX - geometry.radiusX, geometry.centerX + geometry.radiusX, band.topY, band.bottomY + geometry.radiusY, band.color);
    const body = glassFaceMarkup({ background, clipPath: clipUrl(id), className: 'distribution-chart-3d__face--depth' });
    return { def, body };
};

const buildTopCap = (geometry: CoinPileGeometry, band: CoinBand): { def: TrustedHtml; body: TrustedHtml; rim: TrustedHtml } => {
    const id = nextGlassClipId('coincap');
    const def = clipPathDef(id, uiHtml`<ellipse cx="${formatVectorNumber(geometry.centerX)}" cy="${formatVectorNumber(band.topY)}" rx="${formatVectorNumber(geometry.radiusX)}" ry="${formatVectorNumber(geometry.radiusY)}" />`);
    const body = glassFaceMarkup({ background: capFill(geometry.centerX, band.topY, geometry.radiusX, geometry.radiusY, band.color), clipPath: clipUrl(id), className: null });
    const rim = rimEllipse(geometry.centerX, band.topY, geometry.radiusX, geometry.radiusY, 'distribution-chart-3d__rim distribution-chart-3d__rim--bright');
    return { def, body, rim };
};

const buildCoinstackGlassParts = (input: RequestDistributionGlassInput): RequestDistributionGlassParts => {
    if (input.width <= 0 || input.height <= 0 || input.colors.length === 0 || input.dataset.entries.length === 0) {
        return { defs: EMPTY_UI_HTML, bodies: EMPTY_UI_HTML, rims: EMPTY_UI_HTML };
    }
    const geometry = computeCoinPileGeometry(input.width, input.height);
    if (geometry === null) {
        return { defs: EMPTY_UI_HTML, bodies: EMPTY_UI_HTML, rims: EMPTY_UI_HTML };
    }
    const bands = buildCoinBands(input.dataset.entries, input.colors, geometry);
    if (bands.length === 0) {
        return { defs: EMPTY_UI_HTML, bodies: EMPTY_UI_HTML, rims: EMPTY_UI_HTML };
    }
    const defs: TrustedHtml[] = [];
    const bodies: TrustedHtml[] = [groundShadowMarkup({ centerX: geometry.centerX, centerY: geometry.pileBaseY + geometry.radiusY * 0.6, radiusX: geometry.radiusX * 1.05, radiusY: geometry.radiusY * 0.95 })];
    const rims: TrustedHtml[] = [];
    for (const band of bands) {
        const side = buildBandSide(geometry, band);
        defs.push(side.def);
        bodies.push(side.body);
    }
    for (const upper of bands.slice(1)) {
        rims.push(rimPath(frontArcPath(geometry.centerX, upper.bottomY, geometry.radiusX, geometry.radiusY), 'distribution-chart-3d__rim distribution-chart-3d__rim--separator'));
        rims.push(rimPath(frontArcPath(geometry.centerX, upper.bottomY + COIN_SEAM_LIP_OFFSET, geometry.radiusX, geometry.radiusY), 'distribution-chart-3d__rim distribution-chart-3d__rim--lip'));
    }
    const topBand = bands[bands.length - 1];
    if (topBand) {
        const cap = buildTopCap(geometry, topBand);
        defs.push(cap.def);
        bodies.push(cap.body);
        rims.push(cap.rim);
    }
    return { defs: joinUiHtml(defs), bodies: joinUiHtml(bodies), rims: joinUiHtml(rims) };
};

export { buildCoinstackGlassParts };
