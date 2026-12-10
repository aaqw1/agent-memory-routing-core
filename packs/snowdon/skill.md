# Snowdon Towers playbooks

Skill layer. One section per intent: the tools it may call, then its rules.
The first rule is the one-line description `help` shows. A question whose
intent has no section here is refused, so deleting a section switches that
capability off.

## asset_lookup
tools: list_tagged_assets_with_properties
- Look up an asset by Maximo ID or Mark and summarise its record.
- Match the identifier exactly; never pick the nearest one.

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
- List the assets on one level.
- Answer for the named level only; never widen to the whole building.
- A name that covers several levels is asked about, not guessed.

## level_rooms
tools: list_rooms_on_level, list_levels
- List the rooms on one level.

## facility_inventory
tools: list_tagged_assets_with_properties
- Count and list every tagged asset in the building, per level.

## asset_filter
tools: list_tagged_assets_with_properties, list_assets_on_level, list_levels, list_rooms, list_elements_in_room
- Filter assets by status, remaining life, health or manufacturer, or rank the worst / oldest.
- Keep the scope the question gives (them, a room, a level); only an unscoped question covers the whole building.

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
- Say the question cannot be answered from the building's data; never guess.
