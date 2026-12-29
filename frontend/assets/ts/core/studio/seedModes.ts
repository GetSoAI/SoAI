/* SoAI - Studio composer seed modes [frontend/assets/ts/core/studio/seedModes.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonValue } from '@core/types/jsonValues.ts';

type StudioSeedMode = 'default' | 'random' | 'fixed' | 'increment';

const STUDIO_DEFAULT_SEED_MODE: StudioSeedMode = 'random';
const STUDIO_SEED_MODES: readonly StudioSeedMode[] = ['default', 'random', 'fixed', 'increment'];
const isStudioSeedMode = (value: JsonValue | undefined): value is StudioSeedMode => STUDIO_SEED_MODES.some((mode) => mode === value);

export { isStudioSeedMode, STUDIO_DEFAULT_SEED_MODE, STUDIO_SEED_MODES };
export type { StudioSeedMode };
