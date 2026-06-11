from pydantic import BaseModel

from swarm.hashing import canonical_json, content_hash
from swarm.ids import mint_id


class Sample(BaseModel):
    b: int = 1
    a: str = "x"


def test_hash_is_stable_across_equal_instances():
    assert content_hash(Sample()) == content_hash(Sample(a="x", b=1))


def test_canonical_json_sorts_keys():
    assert canonical_json(Sample()) == '{"a":"x","b":1}'


def test_hash_changes_on_any_field_change():
    assert content_hash(Sample()) != content_hash(Sample(a="y"))
    assert content_hash(Sample()) != content_hash(Sample(b=2))


def test_mint_id_uses_kind_prefix_and_hash():
    h = content_hash(Sample())
    assert mint_id("preregistration", h) == f"pre-{h[:16]}"
