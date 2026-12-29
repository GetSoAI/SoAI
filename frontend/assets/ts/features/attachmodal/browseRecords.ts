/* SoAI - Attachment browser presentation records [frontend/assets/ts/features/attachmodal/browseRecords.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { FileExplorerSortColumn } from '@core/fileexplorerbrowser/entrySorting.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { SortState } from '@core/ui/tables/sortableTable.ts';

type AttachBrowseSortState = SortState<FileExplorerSortColumn>;
interface AttachBrowseResult {
    key: string;
    title: string;
    status: string;
    path?: string;
    directory?: { path: string; attachable: boolean } | undefined;
    iconName: IconName;
    typeLabel: string;
    sizeLabel: string;
    modifiedLabel: string;
    sortSize: number;
    sortModified: number;
}

export type { AttachBrowseResult, AttachBrowseSortState };
