/* SoAI - Shared file browser chrome action and label contracts [frontend/assets/ts/core/fileexplorerbrowser/chromeContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { TrustedHtml } from '@core/security/public.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';

type FileBrowserGetIconSync = (iconName: IconName, options?: IconOptions) => TrustedHtml;

interface FileBrowserAddressBarActions {
    readonly navigatePrevious: string;
    readonly navigateNext: string;
    readonly navigateUp: string;
    readonly navigateHome: string;
    readonly refresh: string;
    readonly pathEditSave: string;
}

interface FileBrowserAddressBarLabels {
    readonly addressBar: string;
    readonly breadcrumb: string;
    readonly previous: string;
    readonly next: string;
    readonly up: string;
    readonly home: string;
    readonly editPath: string;
    readonly refresh: string;
    readonly go: string;
}

interface FileBrowserBreadcrumbActions {
    readonly navigatePath: string;
    readonly pathEditStart: string;
}

interface FileBrowserRowActions {
    readonly rowOpen: string;
    readonly selectRow?: string | undefined;
    readonly clearHighlight?: string | undefined;
}

interface FileBrowserRowLabels {
    readonly parent: string;
    readonly empty: string;
    readonly loading: string;
}

export type { FileBrowserAddressBarActions, FileBrowserAddressBarLabels, FileBrowserBreadcrumbActions, FileBrowserGetIconSync, FileBrowserRowActions, FileBrowserRowLabels };
