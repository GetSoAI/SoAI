/* SoAI - Attachment browser sorting policy [frontend/assets/ts/features/attachmodal/browseSorting.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { AttachBrowseResult, AttachBrowseSortState } from '@features/attachmodal/browseRecords.ts';

import { getCurrentLocale } from '@core/languageservice/service.ts';
import { getCollator } from '@core/localization/intlCache.ts';

const compareText = (left: string, right: string, collator: Intl.Collator): number => collator.compare(left, right);

const sortBrowseResults = <TResult extends AttachBrowseResult>(results: readonly TResult[], sortState: AttachBrowseSortState): TResult[] => {
    const multiplier = sortState.direction === 'asc' ? 1 : -1;
    const collator = getCollator(getCurrentLocale(), { sensitivity: 'base' });
    return [...results].sort((left, right) => {
        if ((left.directory !== undefined) !== (right.directory !== undefined)) return left.directory === undefined ? 1 : -1;
        switch (sortState.column) {
            case 'name':
                return multiplier * compareText(left.title, right.title, collator);
            case 'type': {
                const typeComparison = compareText(left.typeLabel, right.typeLabel, collator);
                if (typeComparison !== 0) {
                    return multiplier * typeComparison;
                }
                return compareText(left.title, right.title, collator);
            }
            case 'size':
                return multiplier * (left.sortSize - right.sortSize);
            case 'modified':
                return multiplier * (left.sortModified - right.sortModified);
        }
    });
};

export { sortBrowseResults };
