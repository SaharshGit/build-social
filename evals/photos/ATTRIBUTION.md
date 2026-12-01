# Eval photos

Test photos for the image evals (`uv run buildsocial eval-images`). Resized to 1600 px on the long side;
otherwise unchanged. They stand in for a cafe's own product photos and are never published.

| File | Source | Author | Licence |
|---|---|---|---|
| `chai-glass.jpg` | [Chai in a Glass](https://commons.wikimedia.org/wiki/File:Chai_in_a_Glass.jpg) | Jamie | [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/) |
| `iced-drink.jpg` | [Iced tea with ice cubes](https://commons.wikimedia.org/wiki/File:Iced_tea_with_ice_cubes.jpg) | Editor at Large | [CC BY-SA 2.5](https://creativecommons.org/licenses/by-sa/2.5/) |

`readings/` holds what the photo reader said about each one, saved once with
`uv run buildsocial eval-images --make-readings` so eval runs don't pay to read them again.
