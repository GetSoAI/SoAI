/* SoAI - Shared UI sound contracts [frontend/assets/ts/core/ui/sound/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StorageService } from '@core/storage/StorageService.ts';

type SoundEffectName = 'notificationSuccess' | 'notificationWarning' | 'notificationDanger' | 'microphoneOpen' | 'microphoneClose' | 'voiceCallThinking';

type SoundToneSpec = Readonly<{
    offsetS: number;
    oscType: OscillatorType;
    startHz: number;
    endHz?: number;
    durationS: number;
    attackS: number;
    peakGain: number;
}>;

type SoundEffectPreferences = Pick<StorageService, 'getSoundEffects' | 'getNotificationVolume' | 'getAuthenticatedIdentity'>;

export type { SoundEffectName, SoundEffectPreferences, SoundToneSpec };
