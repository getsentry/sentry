import logging
from collections.abc import Mapping, Sequence

from sentry.api.serializers import Serializer, serialize
from sentry.api.serializers.models.actor import ActorSerializer
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test


class Foo:
    pass


class FooSerializer(Serializer[str]):
    def serialize(self, *args: object, **kwargs: object) -> str:
        return "lol"


class VariadicSerializer(Serializer[dict[str, object]]):
    def serialize(
        self,
        obj: object,
        attrs: Mapping[object, object],
        user: object,
        **kw: object,
    ) -> dict[str, object]:
        return {"kw": kw}


class FailingChildSerializer(Serializer[dict[str, object]]):
    def serialize(
        self,
        obj: object,
        attrs: Mapping[object, object],
        user: object,
        **kwargs: object,
    ) -> dict[str, object]:
        raise Exception


class ParentSerializer(Serializer[dict[str, object]]):
    def get_attrs(
        self, item_list: Sequence[object], user: object, **kwargs: object
    ) -> dict[object, dict[str, object]]:
        return {item: {"child_data": Foo()} for item in item_list}

    def serialize(
        self,
        obj: object,
        attrs: Mapping[object, object],
        user: object,
        **kwargs: object,
    ) -> dict[str, object]:
        return {
            "parent": "something",
            "child": serialize(attrs["child_data"], serializer=FailingChildSerializer()),
        }


@control_silo_test
class BaseSerializerTest(TestCase):
    def test_serialize(self) -> None:
        assert serialize([]) == []
        assert serialize(None) is None

        user = self.create_user()
        # We don't want to assert on the value, just that it serialized
        assert isinstance(serialize(user), dict)

        # explicitly passed serializer
        foo_serializer = FooSerializer()
        assert serialize(user, serializer=foo_serializer) == "lol"

        foo = Foo()
        assert serialize(foo) is foo, "should return the object when unknown"
        assert serialize(foo, serializer=foo_serializer) == "lol"

        rv = serialize([user])
        assert isinstance(rv, list)
        assert len(rv) == 1

        rv = serialize([user, None])
        assert isinstance(rv, list)
        assert len(rv) == 2
        assert rv[1] is None

        rv = serialize([None, user])
        assert isinstance(rv, list)
        assert len(rv) == 2
        assert rv[0] is None
        assert isinstance(rv[1], dict)

    def test_serialize_additional_kwargs(self) -> None:
        foo = Foo()
        user = self.create_user()
        result = serialize(foo, user, VariadicSerializer(), kw="keyword")
        assert result["kw"] == {"kw": "keyword"}

    def test_child_serializer_failure(self) -> None:
        foo = Foo()

        result = serialize(foo, serializer=ParentSerializer())
        assert result["parent"] == "something"
        assert result["child"] is None

    def test_failure_log_leaves_out_the_object(self) -> None:
        with self.assertLogs("sentry.api.serializers.base", logging.ERROR) as logs:
            assert serialize(self.user, serializer=FailingChildSerializer()) is None

        [record] = logs.records
        assert record.__dict__["instance_type"] == "User"
        assert record.__dict__["instance_id"] == self.user.id
        assert self.user not in record.__dict__.values()


class ActorSerializerTest(TestCase):
    def test_user(self) -> None:
        user = self.create_user(email="actor@example.com", name="Actor User")
        result = serialize(user, self.user, ActorSerializer())

        assert result == {
            "type": "user",
            "id": str(user.id),
            "name": user.get_display_name(),
            "email": user.email,
        }

    def test_team(self) -> None:
        team = self.create_team(name="Actor Team", slug="actor-team")
        result = serialize(team, self.user, ActorSerializer())

        assert result == {"type": "team", "id": str(team.id), "name": team.slug}
