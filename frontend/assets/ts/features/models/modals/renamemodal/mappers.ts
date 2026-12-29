/* SoAI - Model renaming modal mapping [frontend/assets/ts/features/models/modals/renamemodal/mappers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { unicodeCodePointLength } from '@core/primitives/text.ts';
import { toTrimmedString } from '@core/normalize.ts';
import type { ModelRecord } from '@core/types/modelTypes.ts';

const resolveModelUniversalId = (model: ModelRecord): string => toTrimmedString(model.universalId);

const hasRenameFormChanges = (currentAlias: string, originalAlias: string): boolean => currentAlias !== originalAlias;

const isModelAliasValid = (alias: string): boolean => unicodeCodePointLength(alias) <= 255;

export { isModelAliasValid, hasRenameFormChanges, resolveModelUniversalId };
