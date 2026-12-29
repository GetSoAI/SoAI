/* SoAI - Color space conversion helpers [frontend/assets/ts/core/theme/colorSpace.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { clampFiniteNumber, clampNumber } from '@core/primitives/clampNumber.ts';
import { normalizeHexColorCanonicalOrNull } from '@core/theme/hexColor.ts';

type RgbColor = { red: number; green: number; blue: number };
type HslColor = { hue: number; saturation: number; lightness: number };
type OklchColor = { lightness: number; chroma: number; hue: number };
type LinearRgb = readonly [number, number, number];

const clamp01 = (value: number): number => {
    return clampFiniteNumber(value, 0, 0, 1);
};

const parseHexColor = (hex: string): RgbColor => {
    const normalized = normalizeHexColorCanonicalOrNull(hex);
    if (!normalized) {
        throw new Error('Invalid hex color');
    }
    const rawHex = normalized.slice(1);
    if (rawHex.length !== 6) {
        throw new Error('Expected 6-digit hex color');
    }
    const red = Number.parseInt(rawHex.slice(0, 2), 16);
    const green = Number.parseInt(rawHex.slice(2, 4), 16);
    const blue = Number.parseInt(rawHex.slice(4, 6), 16);
    if (![red, green, blue].every((channel) => Number.isFinite(channel) && channel >= 0 && channel <= 255)) {
        throw new Error('Invalid RGB channels parsed from hex color');
    }
    return { red, green, blue };
};

const toHexChannel = (value: number): string => {
    const clamped = clampNumber(Math.round(value), 0, 255);
    return clamped.toString(16).padStart(2, '0');
};

const formatHexColor = ({ red, green, blue }: RgbColor): string => {
    return `#${toHexChannel(red)}${toHexChannel(green)}${toHexChannel(blue)}`;
};

const rgbToHsl = ({ red, green, blue }: RgbColor): HslColor => {
    const normalizedRed = red / 255;
    const normalizedGreen = green / 255;
    const normalizedBlue = blue / 255;
    const maximumChannel = Math.max(normalizedRed, normalizedGreen, normalizedBlue);
    const minimumChannel = Math.min(normalizedRed, normalizedGreen, normalizedBlue);
    const channelSpread = maximumChannel - minimumChannel;
    const lightness = (maximumChannel + minimumChannel) / 2;

    if (channelSpread === 0) {
        return { hue: 0, saturation: 0, lightness };
    }

    const saturation = lightness > 0.5 ? channelSpread / (2 - maximumChannel - minimumChannel) : channelSpread / (maximumChannel + minimumChannel);
    let hue = 0;
    if (maximumChannel === normalizedRed) {
        hue = (normalizedGreen - normalizedBlue) / channelSpread + (normalizedGreen < normalizedBlue ? 6 : 0);
    } else if (maximumChannel === normalizedGreen) {
        hue = (normalizedBlue - normalizedRed) / channelSpread + 2;
    } else {
        hue = (normalizedRed - normalizedGreen) / channelSpread + 4;
    }
    hue /= 6;
    return { hue, saturation, lightness };
};

const hueToRgb = (lowerComponent: number, upperComponent: number, hueOffsetInput: number): number => {
    let hueOffset = hueOffsetInput;
    if (hueOffset < 0) hueOffset += 1;
    if (hueOffset > 1) hueOffset -= 1;
    if (hueOffset < 1 / 6) return lowerComponent + (upperComponent - lowerComponent) * 6 * hueOffset;
    if (hueOffset < 1 / 2) return upperComponent;
    if (hueOffset < 2 / 3) return lowerComponent + (upperComponent - lowerComponent) * (2 / 3 - hueOffset) * 6;
    return lowerComponent;
};

const hslToRgb = ({ hue, saturation, lightness }: HslColor): RgbColor => {
    const normalizedHue = clamp01(hue);
    const normalizedSaturation = clamp01(saturation);
    const normalizedLightness = clamp01(lightness);

    if (normalizedSaturation === 0) {
        const neutralChannel = normalizedLightness * 255;
        return { red: neutralChannel, green: neutralChannel, blue: neutralChannel };
    }

    const upperComponent = normalizedLightness < 0.5 ? normalizedLightness * (1 + normalizedSaturation) : normalizedLightness + normalizedSaturation - normalizedLightness * normalizedSaturation;
    const lowerComponent = 2 * normalizedLightness - upperComponent;
    const red = hueToRgb(lowerComponent, upperComponent, normalizedHue + 1 / 3) * 255;
    const green = hueToRgb(lowerComponent, upperComponent, normalizedHue) * 255;
    const blue = hueToRgb(lowerComponent, upperComponent, normalizedHue - 1 / 3) * 255;
    return { red, green, blue };
};

const OKLCH_GAMUT_EPSILON = 1e-6;
const OKLCH_GAMUT_SEARCH_STEPS = 24;

const srgbChannelToLinear = (channel: number): number => {
    const normalized = channel / 255;
    return normalized <= 0.04045 ? normalized / 12.92 : ((normalized + 0.055) / 1.055) ** 2.4;
};

const linearChannelToSrgb = (channel: number): number => {
    const normalized = clamp01(channel);
    return (normalized <= 0.0031308 ? normalized * 12.92 : 1.055 * normalized ** (1 / 2.4) - 0.055) * 255;
};

const rgbToOklch = ({ red, green, blue }: RgbColor): OklchColor => {
    const linearRed = srgbChannelToLinear(red);
    const linearGreen = srgbChannelToLinear(green);
    const linearBlue = srgbChannelToLinear(blue);
    const long = Math.cbrt(0.4122214708 * linearRed + 0.5363325363 * linearGreen + 0.0514459929 * linearBlue);
    const medium = Math.cbrt(0.2119034982 * linearRed + 0.6806995451 * linearGreen + 0.1073969566 * linearBlue);
    const short = Math.cbrt(0.0883024619 * linearRed + 0.2817188376 * linearGreen + 0.6299787005 * linearBlue);
    const axisA = 1.9779984951 * long - 2.428592205 * medium + 0.4505937099 * short;
    const axisB = 0.0259040371 * long + 0.7827717662 * medium - 0.808675766 * short;
    return {
        lightness: 0.2104542553 * long + 0.793617785 * medium - 0.0040720468 * short,
        chroma: Math.hypot(axisA, axisB),
        hue: ((Math.atan2(axisB, axisA) * 180) / Math.PI + 360) % 360
    };
};

const oklchToLinearRgb = ({ lightness, chroma, hue }: OklchColor): LinearRgb => {
    const hueRadians = (hue * Math.PI) / 180;
    const axisA = chroma * Math.cos(hueRadians);
    const axisB = chroma * Math.sin(hueRadians);
    const long = (lightness + 0.3963377774 * axisA + 0.2158037573 * axisB) ** 3;
    const medium = (lightness - 0.1055613458 * axisA - 0.0638541728 * axisB) ** 3;
    const short = (lightness - 0.0894841775 * axisA - 1.291485548 * axisB) ** 3;
    return [4.0767416621 * long - 3.3077115913 * medium + 0.2309699292 * short, -1.2684380046 * long + 2.6097574011 * medium - 0.3413193965 * short, -0.0041960863 * long - 0.7034186147 * medium + 1.707614701 * short];
};

const isLinearRgbInGamut = (channels: LinearRgb): boolean => channels.every((channel) => channel >= -OKLCH_GAMUT_EPSILON && channel <= 1 + OKLCH_GAMUT_EPSILON);

const oklchToRgb = (color: OklchColor): RgbColor => {
    let inGamutChroma = Math.max(0, color.chroma);
    if (!isLinearRgbInGamut(oklchToLinearRgb({ ...color, chroma: inGamutChroma }))) {
        let lowerChroma = 0;
        let upperChroma = inGamutChroma;
        for (let step = 0; step < OKLCH_GAMUT_SEARCH_STEPS; step += 1) {
            const candidateChroma = (lowerChroma + upperChroma) / 2;
            if (isLinearRgbInGamut(oklchToLinearRgb({ ...color, chroma: candidateChroma }))) lowerChroma = candidateChroma;
            else upperChroma = candidateChroma;
        }
        inGamutChroma = lowerChroma;
    }
    const [red, green, blue] = oklchToLinearRgb({ ...color, chroma: inGamutChroma });
    return { red: linearChannelToSrgb(red), green: linearChannelToSrgb(green), blue: linearChannelToSrgb(blue) };
};

export { formatHexColor, hslToRgb, oklchToRgb, parseHexColor, rgbToHsl, rgbToOklch };
export type { HslColor, OklchColor, RgbColor };
