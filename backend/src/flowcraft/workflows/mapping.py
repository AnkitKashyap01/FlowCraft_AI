from collections.abc import Mapping

from flowcraft.workflows.schemas import Reference


class MappingError(ValueError):
    pass


def resolve_inputs(value, incoming, results: Mapping):
    if isinstance(value, dict):
        if "$ref" in value:
            name, *parts = Reference.model_validate(value).path.split(".")
            current = incoming if name == "input" else results.get(name)
            try:
                for part in parts:
                    if isinstance(current, list) and part.isdigit():
                        current = current[int(part)]
                    elif isinstance(current, dict):
                        current = current[part]
                    else:
                        raise KeyError(part)
            except (IndexError, KeyError) as error:
                raise MappingError("A mapped field is unavailable for this run.") from error
            return current
        return {key: resolve_inputs(item, incoming, results) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_inputs(item, incoming, results) for item in value]
    return value
