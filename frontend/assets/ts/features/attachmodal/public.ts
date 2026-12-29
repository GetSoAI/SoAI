/* SoAI - Reusable attachment dialog public surface [frontend/assets/ts/features/attachmodal/public.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export { AttachModalController } from '@features/attachmodal/AttachModalController.ts';
export { createAttachModalDefinition } from '@features/attachmodal/definition.ts';
export { ATTACH_MODAL_ID } from '@features/attachmodal/constants.ts';
export { ATTACH_MODAL_ACTIONS } from '@features/attachmodal/actions.ts';
export type { AttachModalAction } from '@features/attachmodal/actions.ts';
export { ATTACH_MODAL_TABS } from '@features/attachmodal/contracts.ts';
export type { AttachBrowseElements, AttachDraftListElements, AttachKnowledgeElements, AttachLinkElements, AttachModalConsumer, AttachModalContent, AttachModalOpenOptions, AttachModalPolicy, AttachModalSessionContext, AttachModalTab } from '@features/attachmodal/contracts.ts';
export { createCameraCaptureRuntime } from '@features/attachmodal/cameraCapture.ts';
export type { AttachCameraElements } from '@features/attachmodal/cameraCapture.ts';
export { createAttachBrowseElements, createAttachDraftListElements, createAttachKnowledgeElements, createAttachLinkElements, createAttachUploadElements } from '@features/attachmodal/elements.ts';

export { AttachDraftListController } from '@features/attachmodal/AttachDraftListController.ts';
export type { AttachDraftDisplayRecord, AttachDraftEntry, AttachDraftPresentation } from '@features/attachmodal/draftContracts.ts';

export { AttachUploadController, openAttachFilePicker } from '@features/attachmodal/AttachUploadController.ts';
export { AttachLinkController } from '@features/attachmodal/AttachLinkController.ts';

export { AttachBrowseController } from '@features/attachmodal/AttachBrowseController.ts';
export type { AttachBrowseSearchOutcome } from '@features/attachmodal/browseContracts.ts';
export type { AttachBrowseResult } from '@features/attachmodal/browseRecords.ts';
