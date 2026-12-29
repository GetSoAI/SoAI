/* SoAI - Notification gain preference [frontend/assets/ts/core/ui/sound/volume.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export const DEFAULT_NOTIFICATION_VOLUME = 50;
export const isNotificationVolume = <Value>(value: Value): value is Value & number => typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 100;
