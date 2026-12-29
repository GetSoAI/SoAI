/* SoAI - Native PDF preview eligibility [frontend/assets/ts/core/ui/modals/contentpreview/pdfPreview.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getLocation, isPdfViewerEnabled } from '@core/environment/public.ts';
import { isFileBrowserPdfPreviewMimeType } from '@core/fileexplorerbrowser/mediaClassification.ts';
import { createDocumentContentPreviewRequest, createMediaContentPreviewRequest } from '@core/ui/modals/contentpreview/requestFactories.ts';
import type { ContentPreviewNonTextRequest } from '@core/ui/modals/contentpreview/types.ts';

type DocumentPreviewArguments = Parameters<typeof createDocumentContentPreviewRequest>[0] & {
    mimeType: string | null;
    contentLength: number | null;
    pdfSourceUrl: string | null;
};

const isFrameSourceHost = (hostname: string): boolean => hostname.length <= 253 && hostname.split('.').every((label) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(label));

const canPreviewPdfInContentPreview = (mimeType: string | null): boolean => mimeType !== null && isFileBrowserPdfPreviewMimeType(mimeType) && isPdfViewerEnabled() && isFrameSourceHost(getLocation().hostname);

const createDocumentOrPdfContentPreviewRequest = ({ mimeType, contentLength, pdfSourceUrl, ...request }: DocumentPreviewArguments): ContentPreviewNonTextRequest => {
    if (pdfSourceUrl && canPreviewPdfInContentPreview(mimeType)) {
        return createMediaContentPreviewRequest({ ...request, type: 'pdf', sourceUrl: pdfSourceUrl, imageMetadata: { contentType: 'application/pdf', contentLength } });
    }
    return createDocumentContentPreviewRequest(request);
};

export { canPreviewPdfInContentPreview, createDocumentOrPdfContentPreviewRequest };
