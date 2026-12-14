# ComfyUI-VideoToken

Plan a batch of AI video shots before you pay for the first take. Compare **HappyWan, Wan 3.0, Seedance 2.5 and Seedance 2.5 Flash** at live VideoToken rates. The included workflow runs in estimate mode without credentials.

[Download the workflow](example_workflows/budget.json) · [Browser calculator](https://video-token.cc/tools/ai-video-api-cost-calculator?utm_source=github&utm_medium=referral&utm_campaign=comfyui&utm_content=calculator) · [API docs](https://video-token.cc/docs?utm_source=github&utm_medium=referral&utm_campaign=comfyui&utm_content=docs)

## Install

From your ComfyUI folder, run

```sh
git clone https://github.com/yubanmayi/ComfyUI-VideoToken.git custom_nodes/ComfyUI-VideoToken-Budget
```

Restart ComfyUI. Open **example_workflows/budget.json** from this folder and click **Run**. Use a recent version with the built-in Preview Any node. No additional Python packages are required. The separate folder name lets these nodes coexist with the API examples package.

## Free workflow

**Compare clip budgets** fetches public USD rates. Set shot count, takes per shot, duration, resolution and budget. The first output lists all available options. The other outputs refer to the lowest-priced option. The comparison excludes reference videos, token billing and unsupported resolutions.

For example, at $0.05 per second, 100 five-second HappyWan shots cost an estimated $25 for one take each. With two takes each, $30 covers 60 shots. Check the live rate before spending.

**Text to video** starts in estimate mode. Its prompt stays local until you choose paid generation. Connect the summary and video URL strings to Preview Any. The URL output is empty in estimate mode.

## Optional paid generation

1. Get a [VideoToken key](https://video-token.cc/keys?utm_source=github&utm_medium=referral&utm_campaign=comfyui&utm_content=key). Set VIDEOTOKEN_API_KEY in the environment of your private ComfyUI server and restart it. Never put a key in a prompt or exported graph. Anyone able to queue workflows there may be able to spend its credits.
2. Estimate one take and check the model, duration, prompt, ratio and resolution. Enter a unique job name such as glass-001. Set max_usd to the largest quote you accept for **one** submission. This check uses public prices, so provider billing can differ.
3. Choose generate and enable allow_paid only when you intend to spend credits. Run once. Prompts go to VideoToken. The result is a temporary HTTPS link plus a task ID. Treat the URL as private. Download the MP4 promptly. Restore estimate mode before sharing or reusing the graph.
4. To check an existing job, select resume, keep the original model and replace the job name with the task ID. Resume only polls and works with allow_paid off. Each check after the first waits five seconds. Interrupting the client does not cancel the provider task.

### Preventing duplicate submissions

Each server stores request fingerprints and task IDs in ~/.comfyui-videotoken/jobs.sqlite3. With the same key, home directory and job name, a repeat uses the saved task ID. A different prompt with that name is rejected. A missing submit response leaves a reservation. Check the provider dashboard before using a new name. A fresh home directory, removed ledger, rotated key or new name can lead to another paid submission.

## Testing

Run `python -m unittest discover -v` from this folder. The tests use simulated API responses. The free estimator was also checked against live pricing. No paid generation or full desktop UI session was used for this release. This plugin uses a hosted service and contains no model weights.

MIT license for the code. VideoToken service terms and fees apply separately.
