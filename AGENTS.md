# Agent instructions

## Checking indexer status

`app/backend/setup_search_service.py` creates the data source, skillset (`image-vision-vectorize-skillset`), index and indexer (`image-embedding-indexer`), but it doesn't report progress. To check progress, call the Azure AI Search REST API with `az rest`. You need to be signed in with an identity that has a Search data-plane role on the service.

Load the resource names from the azd environment:

The commands below show the default nature dataset. If `AZURE_SEARCH_INDEX` isn't `image-embedding-index`, use `${AZURE_SEARCH_INDEX}-images-indexer` instead of `image-embedding-indexer` in **all** status, run, and reset calls. If `AZURE_IMAGE_CONTAINER` is set, use its value instead of `image-embedding-sample-data`.

```bash
eval "$(azd env get-values | grep -E '^AZURE_(SEARCH_SERVICE|SEARCH_INDEX|STORAGE_ACCOUNT)=')"
SEARCH_URL="https://$AZURE_SEARCH_SERVICE.search.windows.net"
```

Indexer status (overall state, last run result, and recent run history with errors):

```bash
az rest --resource https://search.azure.com \
  --url "$SEARCH_URL/indexers/image-embedding-indexer/status?api-version=2024-07-01" \
  --query "{status:status, last:lastResult.{status:status, processed:itemsProcessed, failed:itemsFailed, errors:errors[].errorMessage}, history:executionHistory[].{status:status, start:startTime, processed:itemsProcessed, failed:itemsFailed}}"
```

Number of documents in the index:

```bash
az rest --resource https://search.azure.com \
  --url "$SEARCH_URL/indexes/$AZURE_SEARCH_INDEX/docs/\$count?api-version=2024-07-01"
```

Number of images in the source container, to compare against the document count:

```bash
az storage blob list --account-name "$AZURE_STORAGE_ACCOUNT" \
  -c image-embedding-sample-data --auth-mode login --num-results "*" --query "length(@)"
```

Tips:

- The top-level `status` (for example `running`) describes the indexer itself, not the last run. Look at `lastResult.status` (`inProgress`, `success`, `transientFailure`, or `persistentFailure`) for the outcome of the most recent run.
- The indexer has no schedule and `maxFailedItems` is `0`, so a single failed image stops the run with `transientFailure`. When the document count is below the blob count, start another run. It picks up where the last run stopped:

  ```bash
  az rest --method post --resource https://search.azure.com \
    --url "$SEARCH_URL/indexers/image-embedding-indexer/run?api-version=2024-07-01"
  ```

- The error `Could not execute skill because the Web Api request failed` usually means the chat model used by the image verbalization skill returned a 429 rate-limit error. Its details include the failing blob, such as `Picture699.jpg`. If it keeps happening, raise the chat deployment's capacity.
- To reprocess every image, call `/indexers/image-embedding-indexer/reset` and then `/run`. A reset incurs the model costs for all images again.

## Testing the MAI-Image-2.7 deployment directly

When `DEPLOY_MAI_IMAGE` is enabled, provisioning sets `AZURE_MAI_ENDPOINT` and `AZURE_MAI_IMAGE_DEPLOYMENT` in the azd environment. To check the deployment without the MCP server, call the generations API with the deployment name as `model`. The response contains a base64-encoded PNG:

```bash
eval "$(azd env get-values | grep -E '^AZURE_MAI_(ENDPOINT|IMAGE_DEPLOYMENT)=')"
az rest --method post --resource https://cognitiveservices.azure.com \
  --url "${AZURE_MAI_ENDPOINT%/}/mai/v1/images/generations" \
  --body "{\"model\": \"$AZURE_MAI_IMAGE_DEPLOYMENT\", \"prompt\": \"A red bicycle\"}" \
  --query "data[0].b64_json" -o tsv | base64 -d > mai-test.png
```

Each call is billed as a generated image.
