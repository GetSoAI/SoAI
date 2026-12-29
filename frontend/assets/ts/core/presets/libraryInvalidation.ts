/* SoAI - Cross-tab and same-window preset library invalidation [frontend/assets/ts/core/presets/libraryInvalidation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { CrossTabPublishOutcome } from '@core/crosstab/channel.ts';
import { dispatchCustomEvent, getEventHub } from '@core/environment/public.ts';
import { requireStateManager } from '@core/state/runtime.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { isObject } from '@core/typeGuards.ts';

type PresetLibraryInvalidationMessage = Readonly<{ version: 1; type: string }>;

interface PresetLibraryInvalidation {
    readonly channelId: string;
    readonly eventName: string;
    readonly message: PresetLibraryInvalidationMessage;
    isMessage(value: JsonValue | null | undefined): boolean;
    publish(sameWindow: boolean): CrossTabPublishOutcome;
    subscribe(listener: () => void, includeSameWindow: boolean): () => void;
}

const createPresetLibraryInvalidation = (options: Readonly<{ channelId: string; eventName: string; messageType: string }>): PresetLibraryInvalidation => {
    const message: PresetLibraryInvalidationMessage = Object.freeze({ version: 1, type: options.messageType });
    const isMessage = (value: JsonValue | null | undefined): boolean => {
        if (!isObject(value)) return false;
        const keys = Object.keys(value);
        return keys.length === 2 && keys.includes('version') && keys.includes('type') && value['version'] === 1 && value['type'] === options.messageType;
    };
    return Object.freeze({
        channelId: options.channelId,
        eventName: options.eventName,
        message,
        isMessage,
        publish: (sameWindow: boolean): CrossTabPublishOutcome => {
            const outcome = requireStateManager().getCrossTabChannel(options.channelId).publish(message);
            if (sameWindow) dispatchCustomEvent(options.eventName, message);
            return outcome;
        },
        subscribe: (listener: () => void, includeSameWindow: boolean): (() => void) => {
            const unsubscribeCrossTab = requireStateManager()
                .getCrossTabChannel(options.channelId)
                .subscribe((received) => {
                    if (isMessage(received)) listener();
                });
            if (!includeSameWindow) return unsubscribeCrossTab;
            const eventHub = getEventHub();
            const handleSameWindow = (event: Event): void => {
                if (event instanceof CustomEvent && isMessage(event.detail)) listener();
            };
            eventHub.addEventListener(options.eventName, handleSameWindow);
            return (): void => {
                unsubscribeCrossTab();
                eventHub.removeEventListener(options.eventName, handleSameWindow);
            };
        }
    });
};

export { createPresetLibraryInvalidation };
export type { PresetLibraryInvalidation, PresetLibraryInvalidationMessage };
