# Snowdon Towers playbooks

Skill layer. One section per intent: the tools it may call, then its rules.
The first rule is the one-line description `help` shows. A question whose
intent has no section here is refused, so deleting a section switches that
capability off.

The `tools:` line is enforced by the engine (a handler that calls anything else
is stopped). The rules below it are the handler's contract, written for people
and for the LLM (it is given the first one); the handler code is what keeps them, and the golden set
(`evals.jsonl`) is what checks it.

## asset_lookup
tools: list_tagged_assets_with_properties
- Look up an asset by Maximo ID or Mark and summarise its record.
- Match the identifier exactly; never pick the nearest one.
- "it" after an answer that listed several assets is asked about, not guessed.

## asset_param
tools: list_tagged_assets_with_properties
- Read out one property of one asset (status, remaining life, health, maker, year built).

## asset_location
tools: list_tagged_assets_with_properties, list_rooms
- Say which level and room an asset is in.
- When the model binds the asset to no room, say so instead of guessing one.

## room_contents
tools: list_rooms, list_elements_in_room
- List the tagged assets inside a room named by its number.

## level_inventory
tools: list_assets_on_level, list_levels
- List the assets on one level, or on each level named.
- Answer for the named levels only; never widen to the whole building.
- A name that covers several levels is asked about, not guessed.

## level_rooms
tools: list_rooms_on_level, list_levels
- List the rooms on one level.

## facility_inventory
tools: list_tagged_assets_with_properties
- Count and list every tagged asset in the building, per level.
- Only for a question with no condition left unread.

## asset_filter
tools: list_tagged_assets_with_properties, list_assets_on_level, list_levels, list_rooms, list_elements_in_room
- Filter assets by status, remaining life, health, year built or manufacturer, or rank the worst / oldest.
- Keep the scope the question gives (them, a room, a level); only an unscoped question covers the whole building.
- State the rule that was applied in the answer, with its comparison ("< 3", not "about 3").

## set_param
tools: list_tagged_assets_with_properties
- Read one property for every asset in the last answer.

## clarify_level
tools: list_tagged_assets_with_properties
- Ask which level when a question needs one; offer only levels that hold assets.

## known_gap
tools:
- Say plainly what this building's data does not contain.

## help
tools:
- List what this agent can do.

## fallback
tools:
- Say the question cannot be answered, and name the words that were not understood; never answer a wider question.
