/* SoAI - Content preview image viewer metadata state [frontend/assets/ts/core/ui/modals/contentpreview/imageViewerMetadataState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveFileMimeType } from '@core/media/mimeTypes.ts';
import { resolveContentPreviewMediaFormatLabel } from '@core/ui/modals/contentpreview/mediaInfo.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { loadContentPreviewImageMetadata, resolveContentPreviewImageSizeLabel } from '@core/ui/modals/contentpreview/imageViewerMetadata.ts';
import type { ContentPreviewImageViewerRefs } from '@core/ui/modals/contentpreview/imageViewerDom.ts';
import type { ContentPreviewImageMetadata, ContentPreviewSourceReference } from '@core/ui/modals/contentpreview/types.ts';

type MountArguments = Readonly<{
    refs: ContentPreviewImageViewerRefs;
    sourceUrl: string;
    title: string;
    sourceReference: ContentPreviewSourceReference | null;
    imageMetadata: ContentPreviewImageMetadata | null;
    metadataAbort: AbortController | null;
    setMetadataAbort: (controller: AbortController | null) => void;
    handleMetadataReady: () => void;
}>;

const applyContentPreviewImageViewerMetadata = ({ refs, sourceUrl, title, sourceReference, imageMetadata, metadataAbort, setMetadataAbort, handleMetadataReady }: MountArguments): void => {
    metadataAbort?.abort();
    const applyMetadata = (metadata: ContentPreviewImageMetadata): void => {
        refs.format.value.textContent = resolveContentPreviewMediaFormatLabel({ contentType: metadata.contentType, sourceReference, sourceUrl, title, documentRef: refs.viewer.ownerDocument });
        refs.size.value.textContent = resolveContentPreviewImageSizeLabel(metadata.contentLength);
        handleMetadataReady();
    };
    if (imageMetadata) {
        applyMetadata(imageMetadata);
        if (!/^\/api\/v1\/webui\/conversations\/[^/]+\/attachments\/[^/?]+\/content(?:\?|$)/.test(sourceUrl)) {
            setMetadataAbort(null);
            return;
        }
    }

    const nextAbort = new AbortController();
    setMetadataAbort(nextAbort);
    terminateHandledPromise(
        (async () => {
            const metadata = await loadContentPreviewImageMetadata(sourceUrl, nextAbort.signal);
            if (nextAbort.signal.aborted) {
                return;
            }
            setMetadataAbort(null);
            applyMetadata({
                contentType: resolveFileMimeType({ contentTypes: [metadata.contentType, imageMetadata?.contentType ?? null] }),
                contentLength: metadata.contentLength ?? imageMetadata?.contentLength ?? null
            });
        })()
    );
};

export { applyContentPreviewImageViewerMetadata };
