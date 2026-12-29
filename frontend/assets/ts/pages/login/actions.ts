/* SoAI - Login page actions [frontend/assets/ts/pages/login/actions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createActionIdSet } from '@core/dom/actions/actionIdGuard.ts';

const LOGIN_ACTION_SUBMIT = 'login:submit';

const { guard: isLoginActionId } = createActionIdSet(LOGIN_ACTION_SUBMIT);

export { LOGIN_ACTION_SUBMIT, isLoginActionId };
