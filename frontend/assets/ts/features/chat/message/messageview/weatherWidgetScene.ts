/* SoAI - Chat feature weather widget layered sky scenes [frontend/assets/ts/features/chat/message/messageview/weatherWidgetScene.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ChatMessageRenderHost } from '@features/chat/message/messageview/types.ts';

type WeatherSceneType = 'sun' | 'moon' | 'cloud' | 'rain' | 'snow' | 'thunder' | 'fog';
type WeatherSceneLayerName = 'sun' | 'sun-rays' | 'moon' | 'star' | 'cloud' | 'cloud-grey' | 'cloud-storm' | 'drop' | 'flake' | 'bolt' | 'mist' | 'gust';
type WeatherSceneLayerRole = 'main' | 'back' | 'alternate';
type WeatherPrecipitationAmount = 'light' | 'moderate' | 'heavy';
type WeatherWindLevel = 'calm' | 'breezy' | 'windy';

interface WeatherSceneLayer {
    readonly name: WeatherSceneLayerName;
    readonly x: number;
    readonly y: number;
    readonly scale: number;
    readonly role: WeatherSceneLayerRole;
    readonly shape: number | null;
}

interface WeatherScene {
    readonly layers: readonly WeatherSceneLayer[];
    readonly amount: WeatherPrecipitationAmount;
    readonly windLevel: WeatherWindLevel;
    readonly signature: string;
}

interface WeatherSceneConditions {
    readonly conditionType: string;
    readonly isDay: boolean;
    readonly precipitationProbability: number;
    readonly windKilometersPerHour: number;
    readonly boltShapes: readonly number[];
}

const ARTWORK_SIZE = 128;
const ARTWORK_CENTRE = ARTWORK_SIZE / 2;
const WINDY_KILOMETERS_PER_HOUR = 28;
const BREEZY_KILOMETERS_PER_HOUR = 12;
const HEAVY_PRECIPITATION_PERCENT = 75;
const MODERATE_PRECIPITATION_PERCENT = 40;
const BOLT_SHAPE_COUNT = 6;
const BOLT_STRIKE_COUNT = 4;
const HASH_OFFSET = 2166136261;
const HASH_PRIME = 16777619;
const SHUFFLE_MULTIPLIER = 1664525;
const SHUFFLE_INCREMENT = 1013904223;

const layer = (name: WeatherSceneLayerName, horizontal: number = ARTWORK_CENTRE, vertical: number = ARTWORK_CENTRE, scale: number = 1, role: WeatherSceneLayerRole = 'main', shape: number | null = null): WeatherSceneLayer => ({ name, x: ((horizontal - ARTWORK_CENTRE) / ARTWORK_SIZE) * 100, y: ((vertical - ARTWORK_CENTRE) / ARTWORK_SIZE) * 100, scale, role, shape });

const DROP_LAYERS: readonly WeatherSceneLayer[] = [layer('drop', 44, 98), layer('drop', 66, 98), layer('drop', 88, 98), layer('drop', 55, 112, 0.8), layer('drop', 77, 112, 0.8), layer('drop', 33, 112, 0.7), layer('drop', 99, 112, 0.7)];
const FLAKE_LAYERS: readonly WeatherSceneLayer[] = [layer('flake', 44, 101), layer('flake', 86, 101), layer('flake', 65, 114, 0.72), layer('flake', 26, 112, 0.6), layer('flake', 104, 112, 0.6)];
const STORM_DROP_LAYERS: readonly WeatherSceneLayer[] = [layer('drop', 34, 102, 0.8), layer('drop', 98, 102, 0.8), layer('drop', 46, 116, 0.7)];
const STAR_LAYERS: readonly WeatherSceneLayer[] = [layer('star', 96, 26, 1.2), layer('star', 112, 52, 0.8), layer('star', 84, 50, 0.55)];
const MIST_LAYERS: readonly WeatherSceneLayer[] = [layer('mist', 52, 84), layer('mist', 76, 98, 1.05), layer('mist', 52, 112, 0.75)];
const GUST_LAYERS: readonly WeatherSceneLayer[] = [layer('gust', 50, 44, 0.85), layer('gust', 74, 104, 0.65)];
const DROP_COUNTS: Readonly<Record<WeatherPrecipitationAmount, number>> = { light: 3, moderate: 5, heavy: 7 };
const FLAKE_COUNTS: Readonly<Record<WeatherPrecipitationAmount, number>> = { light: 3, moderate: 4, heavy: 5 };

const resolveWeatherSceneType = (conditionType: string, isDay: boolean): WeatherSceneType => {
    const normalized = conditionType.trim().toLowerCase();
    if (normalized === 'clear' || normalized === 'mostly_clear') return isDay ? 'sun' : 'moon';
    if (normalized === 'fog') return 'fog';
    if (normalized === 'snow') return 'snow';
    if (normalized.includes('thunder')) return 'thunder';
    if (normalized.includes('rain') || normalized.includes('drizzle') || normalized === 'showers') return 'rain';
    return 'cloud';
};

const composeSceneLayers = (type: WeatherSceneType, conditionType: string, amount: WeatherPrecipitationAmount, boltShapes: readonly number[]): readonly WeatherSceneLayer[] => {
    const isMostlyClear = conditionType === 'mostly_clear';
    if (type === 'sun') return [layer('sun-rays'), layer('sun'), ...(isMostlyClear ? [layer('cloud', 92, 96, 0.46)] : [])];
    if (type === 'moon') return [layer('moon'), ...STAR_LAYERS, ...(isMostlyClear ? [layer('cloud-grey', 88, 98, 0.46)] : [])];
    if (type === 'rain') return [layer('cloud-storm', 92, 50, 0.58, 'back'), layer('cloud-grey', 60, 58), ...DROP_LAYERS.slice(0, DROP_COUNTS[amount])];
    if (type === 'snow') return [layer('cloud-grey', 92, 50, 0.58, 'back'), layer('cloud', 60, 58), ...FLAKE_LAYERS.slice(0, FLAKE_COUNTS[amount])];
    if (type === 'thunder') return [layer('cloud-grey', 94, 50, 0.56, 'back'), ...boltShapes.map((shape, order) => layer('bolt', ARTWORK_CENTRE, ARTWORK_CENTRE, 1, order === 0 ? 'main' : 'alternate', shape)), layer('cloud-storm', 62, 58), ...(amount === 'light' ? [] : STORM_DROP_LAYERS)];
    if (type === 'fog') return [layer('cloud-grey', 64, 56), ...MIST_LAYERS];
    if (conditionType === 'partly_cloudy') return [layer('sun-rays', 88, 44, 0.6, 'back'), layer('sun', 88, 44, 0.6, 'back'), layer('cloud', 54, 78)];
    return [layer('cloud-grey', 88, 52, 0.62, 'back'), layer('cloud', 56, 76)];
};

const composeWeatherScene = (conditions: WeatherSceneConditions): WeatherScene => {
    const conditionType = conditions.conditionType.trim().toLowerCase();
    const amount: WeatherPrecipitationAmount = conditions.precipitationProbability >= HEAVY_PRECIPITATION_PERCENT ? 'heavy' : conditions.precipitationProbability >= MODERATE_PRECIPITATION_PERCENT ? 'moderate' : 'light';
    const windLevel: WeatherWindLevel = conditions.windKilometersPerHour >= WINDY_KILOMETERS_PER_HOUR ? 'windy' : conditions.windKilometersPerHour >= BREEZY_KILOMETERS_PER_HOUR ? 'breezy' : 'calm';
    const layers = [...composeSceneLayers(resolveWeatherSceneType(conditionType, conditions.isDay), conditionType, amount, conditions.boltShapes), ...(windLevel === 'windy' ? GUST_LAYERS : [])];
    return { layers, amount, windLevel, signature: JSON.stringify([layers, amount, windLevel]) };
};

const resolveWeatherBoltShapes = (seed: string): readonly number[] => {
    let state = HASH_OFFSET;
    for (const character of seed) state = Math.imul(state ^ (character.codePointAt(0) ?? 0), HASH_PRIME) >>> 0;
    const available = Array.from({ length: BOLT_SHAPE_COUNT }, (_shape, index) => index + 1);
    const strikes: number[] = [];
    while (strikes.length < BOLT_STRIKE_COUNT) {
        state = (Math.imul(state, SHUFFLE_MULTIPLIER) + SHUFFLE_INCREMENT) >>> 0;
        strikes.push(...available.splice(Math.floor((state / 2 ** 32) * available.length), 1));
    }
    return strikes;
};

const renderWeatherScene = (host: ChatMessageRenderHost, scene: WeatherScene, slot: number | null): string => {
    const orders = new Map<WeatherSceneLayerName, number>();
    const layers = scene.layers.map((sceneLayer) => {
        const order = orders.get(sceneLayer.name) ?? 0;
        orders.set(sceneLayer.name, order + 1);
        const role = sceneLayer.role === 'main' ? '' : ` data-role="${sceneLayer.role}"`;
        const shape = sceneLayer.shape === null ? '' : ` data-shape="${String(sceneLayer.shape)}"`;
        const placement = [`--assistant-weather-layer-x:${sceneLayer.x.toFixed(1)}%`, `--assistant-weather-layer-y:${sceneLayer.y.toFixed(1)}%`, `--assistant-weather-layer-scale:${String(sceneLayer.scale)}`, `--assistant-weather-layer-order:${String(order)}`].join(';');
        return `<i class="assistant-weather-widget__scene-layer" data-layer="${sceneLayer.name}"${role}${shape} style="${host.escapeAttribute(placement)}"></i>`;
    });
    const slotAttribute = slot === null ? '' : ` data-scene-slot="${String(slot)}"`;
    return `<span class="assistant-weather-widget__scene"${slotAttribute} data-wind="${scene.windLevel}" data-amount="${scene.amount}" aria-hidden="true">${layers.join('')}</span>`;
};

export { composeWeatherScene, renderWeatherScene, resolveWeatherBoltShapes };
export type { WeatherScene };
