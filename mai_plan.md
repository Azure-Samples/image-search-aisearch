# Plan: add an MAI-Image-2.7 deployment

Research notes from Microsoft Learn. Nothing here has been implemented or deployed yet.

## Model

| Setting | Value |
|---|---|
| Model | `MAI-Image-2.7` |
| Publisher / format | `Microsoft` |
| Version | `2026-11-02` |
| SKU | `GlobalStandard` |
| Example capacity | `1` |

## APIs

- Generate: `POST https://<resource>.services.ai.azure.com/mai/v1/images/generations`
- Edit: `POST https://<resource>.services.ai.azure.com/mai/v1/images/edits`
  - Accepts up to five JPEG or PNG reference images.
- Put the deployment name in the request's `model` field.
- Responses return base64 PNG data in `data[].b64_json`.
- Keyless auth: Entra ID token with scope `https://cognitiveservices.azure.com/.default`.

## Proposed infrastructure approach

1. Add a separate Foundry (AI Services, `kind: AIServices`) account in `infra/main.bicep`. Don't assume the existing `kind: OpenAI` account can host MAI models.
2. Add a model deployment on that account with the settings above, with parameters for name, version, SKU and capacity, mapped in `infra/main.parameters.json`.
3. Give the signed-in user (and the app identity, when apps are deployed) the `Cognitive Services User` role on the new account.
4. Output the endpoint and deployment name so the apps can read them from the azd environment.

## Before implementing

- Learn's region table had no row for 2.7. Check the live model catalog and quota for the subscription and pick a region. Avoid East US, West US and Sweden Central.
- Decide how the app uses it: generate images from a prompt, edit or find variants of indexed images, or both.
