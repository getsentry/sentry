from collections.abc import Sequence

from snuba_sdk import BooleanCondition, Column, Condition, Op

from sentry.api.serializers import bulk_fetch_project_latest_releases
from sentry.models.project import Project
from sentry.sentry_metrics.querying.data.mapping.base import (
    Mapper,
    MapperConfig,
    get_or_create_mapper,
)
from sentry.sentry_metrics.querying.errors import LatestReleaseNotFoundError
from sentry.sentry_metrics.querying.types import QueryCondition
from sentry.sentry_metrics.querying.visitors.base import QueryConditionVisitor


class LatestReleaseTransformationVisitor(QueryConditionVisitor[QueryCondition]):
    """
    Visitor that recursively transforms all the conditions in the form `release:latest` by transforming them to
    `release IN [x, y, ...]` where `x` and `y` are the latest releases belonging to the supplied projects.
    """

    def __init__(self, projects: Sequence[Project]):
        self._projects = projects

    def _visit_condition(self, condition: Condition) -> QueryCondition:
        if not isinstance(condition.lhs, Column):
            return condition

        if not (
            condition.lhs.name == "release"
            and isinstance(condition.rhs, str)
            and condition.rhs == "latest"
        ):
            return condition

        latest_releases = bulk_fetch_project_latest_releases(self._projects)
        if not latest_releases:
            raise LatestReleaseNotFoundError(
                "Latest release(s) not found for the supplied projects"
            )

        return Condition(
            lhs=condition.lhs,
            op=Op.IN,
            rhs=[latest_release.version for latest_release in latest_releases],
        )


class MapperConditionVisitor(QueryConditionVisitor[QueryCondition]):
    def __init__(self, projects: Sequence[Project], mapper_config: MapperConfig):
        self.projects = projects
        self.mapper_config = mapper_config
        self.mappers: list[Mapper] = []

    def _visit_condition(self, condition: Condition) -> Condition:
        lhs = condition.lhs
        rhs = condition.rhs

        if isinstance(lhs, Column):
            mapper = get_or_create_mapper(self.mapper_config, self.mappers, from_key=lhs.name)
            if mapper:
                new_lhs = Column(mapper.to_key)
                if isinstance(rhs, list):
                    new_rhs = [mapper.forward(self.projects, element) for element in rhs]
                else:
                    new_rhs = mapper.forward(self.projects, rhs)

                return Condition(lhs=new_lhs, op=condition.op, rhs=new_rhs)

        return condition

    def _visit_boolean_condition(self, boolean_condition: BooleanCondition) -> BooleanCondition:
        conditions = []
        for condition in boolean_condition.conditions:
            conditions.append(self.visit(condition))

        return BooleanCondition(op=boolean_condition.op, conditions=conditions)
