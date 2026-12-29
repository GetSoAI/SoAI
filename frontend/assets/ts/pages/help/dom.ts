/* SoAI - Help page DOM contracts [frontend/assets/ts/pages/help/dom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { HelpUiRefs } from '@pages/help/types.ts';

interface HelpDomHost {
    requireHTMLElement: (selector: string, context?: Element | undefined) => HTMLElement;
}

export const requireHelpRoot = (host: HelpDomHost): HTMLElement => host.requireHTMLElement('#help-root');
export const requireHelpLogo = (host: HelpDomHost): HTMLElement => host.requireHTMLElement('.logo-ui-help');

export const requireHelpUi = (host: HelpDomHost): HelpUiRefs => {
    return {
        root: requireHelpRoot(host),
        logo: requireHelpLogo(host)
    };
};
