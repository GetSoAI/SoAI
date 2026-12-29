/* SoAI - Automation page locale [frontend/assets/ts/pages/automation/widgets/calendar/locale.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requireStorageService } from '@core/storage/runtime.ts';
import { resolveWeekStart, type WeekStart } from '@core/time/localCalendar.ts';
import { getResolvedLocalizationLocale } from '@core/localization/public.ts';
import { isString } from '@core/typeGuards.ts';

const resolveAutomationLocalizationLocale = (): string => {
    const locale = getResolvedLocalizationLocale();
    if (!isString(locale) || !locale.trim()) {
        throw new Error('Automation localization locale could not be resolved');
    }
    return locale.trim();
};

const resolveAutomationWeekStart = (): WeekStart => resolveWeekStart(requireStorageService().getFirstDayOfWeek(), resolveAutomationLocalizationLocale());

export { resolveAutomationWeekStart };
