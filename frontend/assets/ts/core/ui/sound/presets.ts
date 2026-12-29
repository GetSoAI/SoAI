/* SoAI - Shared UI presets [frontend/assets/ts/core/ui/sound/presets.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { SoundEffectName, SoundToneSpec } from '@core/ui/sound/types.ts';

const SOUND_EFFECT_PRESETS: Readonly<Record<SoundEffectName, readonly SoundToneSpec[]>> = Object.freeze({
    notificationSuccess: [
        {
            offsetS: 0,
            oscType: 'sine',
            startHz: 554,
            durationS: 0.155,
            attackS: 0.01,
            peakGain: 0.12
        },
        {
            offsetS: 0.074,
            oscType: 'sine',
            startHz: 831,
            durationS: 0.205,
            attackS: 0.01,
            peakGain: 0.112
        }
    ],
    notificationWarning: [
        {
            offsetS: 0,
            oscType: 'sine',
            startHz: 763,
            durationS: 0.191,
            attackS: 0.005,
            peakGain: 0.11
        },
        {
            offsetS: 0,
            oscType: 'sine',
            startHz: 1810,
            durationS: 0.112,
            attackS: 0.004,
            peakGain: 0.047
        },
        {
            offsetS: 0.107,
            oscType: 'sine',
            startHz: 609,
            durationS: 0.248,
            attackS: 0.007,
            peakGain: 0.123
        },
        {
            offsetS: 0.107,
            oscType: 'sine',
            startHz: 1445,
            durationS: 0.111,
            attackS: 0.005,
            peakGain: 0.038
        }
    ],
    notificationDanger: [
        {
            offsetS: 0,
            oscType: 'sine',
            startHz: 440,
            durationS: 0.221,
            attackS: 0.011,
            peakGain: 0.096
        },
        {
            offsetS: 0,
            oscType: 'sine',
            startHz: 523,
            durationS: 0.141,
            attackS: 0.009,
            peakGain: 0.049
        },
        {
            offsetS: 0.11,
            oscType: 'sine',
            startHz: 370,
            durationS: 0.179,
            attackS: 0.014,
            peakGain: 0.108
        }
    ],
    microphoneOpen: [
        {
            offsetS: 0,
            oscType: 'sine',
            startHz: 740,
            durationS: 0.077,
            attackS: 0.004,
            peakGain: 0.078
        },
        {
            offsetS: 0.047,
            oscType: 'sine',
            startHz: 1109,
            durationS: 0.085,
            attackS: 0.004,
            peakGain: 0.065
        },
        {
            offsetS: 0.092,
            oscType: 'sine',
            startHz: 932,
            durationS: 0.195,
            attackS: 0.01,
            peakGain: 0.089
        }
    ],
    microphoneClose: [
        {
            offsetS: 0,
            oscType: 'sine',
            startHz: 784,
            endHz: 622,
            durationS: 0.155,
            attackS: 0.014,
            peakGain: 0.085
        },
        {
            offsetS: 0,
            oscType: 'sine',
            startHz: 554,
            endHz: 622,
            durationS: 0.155,
            attackS: 0.016,
            peakGain: 0.062
        }
    ],
    voiceCallThinking: [
        {
            offsetS: 0,
            oscType: 'sine',
            startHz: 831,
            durationS: 0.108,
            attackS: 0.008,
            peakGain: 0.037
        },
        {
            offsetS: 0.156,
            oscType: 'sine',
            startHz: 831,
            durationS: 0.162,
            attackS: 0.015,
            peakGain: 0.017
        }
    ]
});

export { SOUND_EFFECT_PRESETS };
