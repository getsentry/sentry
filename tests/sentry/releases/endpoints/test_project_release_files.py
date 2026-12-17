import uuid
from datetime import timedelta

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from sentry.constants import RELEASE_FILES_API_DEPRECATION_DATE
from sentry.models.distribution import Distribution
from sentry.models.files.file import File
from sentry.models.release import Release
from sentry.models.releasefile import ARTIFACT_INDEX_FILENAME, ReleaseFile
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time


class ReleaseFilesListTest(APITestCase):
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_simple(self) -> None:
        project = self.create_project(name="foo")

        release = Release.objects.create(organization_id=project.organization_id, version="1")
        release.add_project(project)

        releasefile = ReleaseFile.objects.create(
            organization_id=project.organization_id,
            release_id=release.id,
            file=File.objects.create(name="application.js", type="release.file"),
            name="http://example.com/application.js",
        )

        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": project.organization.slug,
                "project_id_or_slug": project.slug,
                "version": release.version,
            },
        )

        self.login_as(user=self.user)

        response = self.client.get(url)

        assert response.status_code == 200, response.content
        assert response["X-Sentry-Deprecation-Date"] == (
            RELEASE_FILES_API_DEPRECATION_DATE.isoformat()
        )
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(releasefile.id)

    def test_with_archive(self) -> None:
        project = self.project
        release = self.release
        self.login_as(user=self.user)
        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": project.organization.slug,
                "project_id_or_slug": project.slug,
                "version": release.version,
            },
        )

        # Nothing there yet
        response = self.client.get(url)
        assert response.status_code == 200, response.content
        assert len(response.data) == 0

        def create_release_file(**kwargs: object) -> ReleaseFile:
            name = uuid.uuid4().hex
            return ReleaseFile.objects.create(
                organization_id=project.organization_id,
                release_id=release.id,
                file=File.objects.create(name=name, type="release.file"),
                name=name,
                **kwargs,
            )

        # artifact count of 0 is excluded
        create_release_file(artifact_count=0)
        response = self.client.get(url)
        assert response.status_code == 200, response.content
        assert len(response.data) == 0

        # artifact index without artifact_count is excluded
        self.create_release_archive()
        ReleaseFile.objects.get(release_id=release.id, name=ARTIFACT_INDEX_FILENAME).update(
            artifact_count=None
        )
        response = self.client.get(url)
        assert response.status_code == 200, response.content
        assert len(response.data) == 0

        # artifact index with artifact_count=0 is excluded
        ReleaseFile.objects.get(release_id=release.id, name=ARTIFACT_INDEX_FILENAME).update(
            artifact_count=0
        )
        response = self.client.get(url)
        assert response.status_code == 200, response.content
        assert len(response.data) == 0

        # artifact index with artifact_count is included
        ReleaseFile.objects.get(release_id=release.id, name=ARTIFACT_INDEX_FILENAME).update(
            artifact_count=42
        )
        response = self.client.get(url)
        assert response.status_code == 200, response.content
        assert len(response.data) == 2

        # Individual file with artifact_count=None is included
        create_release_file(artifact_count=None)
        response = self.client.get(url)
        assert response.status_code == 200, response.content
        assert len(response.data) == 3

        # Individual file with artifact_count=1 is included
        create_release_file(artifact_count=1)
        response = self.client.get(url)
        assert response.status_code == 200, response.content
        assert len(response.data) == 4

        # Additional dist is included
        self.create_release_archive(
            dist=Distribution.objects.create(
                organization_id=self.organization.id, release=release, name="foo"
            )
        )
        response = self.client.get(url)
        assert response.status_code == 200, response.content
        assert len(response.data) == 6

        # All returned objects have the same keys, regardless of their data source:
        assert all(data.keys() == response.data[0].keys() for data in response.data)

    def test_sort_order(self) -> None:
        self.login_as(user=self.user)
        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
                "version": self.release.version,
            },
        )
        self.create_release_archive()
        response = self.client.get(url)
        assert response.status_code == 200, response.content
        assert len(response.data) == 2
        assert response.data[0]["name"] == "~/index.js"
        assert response.data[1]["name"] == "~/index.js.map"

    def test_archive_name_search(self) -> None:
        self.login_as(user=self.user)
        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
                "version": self.release.version,
            },
        )
        self.create_release_archive()
        response = self.client.get(url + "?query=map")
        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["name"] == "~/index.js.map"

    def test_archive_checksum_search(self) -> None:
        self.login_as(user=self.user)
        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
                "version": self.release.version,
            },
        )
        self.create_release_archive()

        response = self.client.get(url + "?checksum=3004341003e829253143f75eac9367167ef8d5ea")
        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["name"] == "~/index.js"

        response = self.client.get(url + "?checksum=4a1d80f5e1e09c9de78ca449b666e833193d84d7")
        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["name"] == "~/index.js.map"

        response = self.client.get(
            url
            + "?checksum=3004341003e829253143f75eac9367167ef8d5ea&checksum=4a1d80f5e1e09c9de78ca449b666e833193d84d7"
        )
        assert response.status_code == 200, response.content
        assert len(response.data) == 2
        assert response.data[0]["name"] == "~/index.js"
        assert response.data[1]["name"] == "~/index.js.map"

        response = self.client.get(url + "?checksum=0000111122223333444455556666777788889999")
        assert response.status_code == 200, response.content
        assert len(response.data) == 0

    def test_archive_queries_should_be_narrowing_search(self) -> None:
        self.login_as(user=self.user)
        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
                "version": self.release.version,
            },
        )
        self.create_release_archive()

        # Found `index.js` and `index.js.map` by name, but only `index.js` by checksum.
        response = self.client.get(
            url + "?query=index&checksum=3004341003e829253143f75eac9367167ef8d5ea"
        )
        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["name"] == "~/index.js"

        # Found `index.js` and `index.js.map` by name, but nothing by checksum.
        response = self.client.get(
            url + "?query=index&checksum=0000111122223333444455556666777788889999"
        )
        assert response.status_code == 200, response.content
        assert len(response.data) == 0

    def test_archive_paging(self) -> None:
        self.login_as(user=self.user)
        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
                "version": self.release.version,
            },
        )
        self.create_release_archive()
        response = self.client.get(url + "?cursor=0:1:0&per_page=1")
        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["name"] == "~/index.js"

        response = self.client.get(url + "?cursor=1:1:0&per_page=1")
        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["name"] == "~/index.js.map"

    def test_listing_does_not_renew_date_accessed(self) -> None:
        releasefile = self.create_release_file(
            release_id=self.release.id,
            file=self.create_file(name="application.js", type="release.file"),
        )
        date_accessed = before_now(days=60)
        ReleaseFile.objects.filter(id=releasefile.id).update(date_accessed=date_accessed)

        self.login_as(user=self.user)
        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
                "version": self.release.version,
            },
        )
        response = self.client.get(url)

        assert response.status_code == 200, response.content
        assert response.data[0]["id"] == str(releasefile.id)
        releasefile.refresh_from_db()
        assert releasefile.date_accessed == date_accessed

    @override_settings(SENTRY_SELF_HOSTED=False, SENTRY_API_DEPRECATION_BROWNOUTS=True)
    def test_never_browns_out(self) -> None:
        # sentry-cli 2.4-2.12 lists release files to dedupe source map uploads and fails the
        # upload if this errors.
        release = Release.objects.create(organization_id=self.organization.id, version="1")
        release.add_project(self.project)
        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "project_id_or_slug": self.project.slug,
                "version": release.version,
            },
        )
        brownout = RELEASE_FILES_API_DEPRECATION_DATE + timedelta(days=1, hours=12)

        with freeze_time(brownout):
            token = self.create_user_auth_token(user=self.user, scope_list=["project:releases"])
            auth = f"Bearer {token.plaintext_token}"
            for query in ({}, {"checksum": "a" * 40}):
                response = self.client.get(url, query, HTTP_AUTHORIZATION=auth)
                assert response.status_code == 200, response.content
                assert response["X-Sentry-Deprecation-Date"] == (
                    RELEASE_FILES_API_DEPRECATION_DATE.isoformat()
                )
                assert response.data == []

            response = self.client.post(
                url,
                {
                    "name": "http://example.com/application.js",
                    "file": SimpleUploadedFile("a.js", b"a"),
                },
                format="multipart",
                HTTP_AUTHORIZATION=auth,
            )
            assert response.status_code == 410, response.content


class ReleaseFileCreateTest(APITestCase):
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_simple(self) -> None:
        project = self.create_project(name="foo")

        release = Release.objects.create(organization_id=project.organization_id, version="1")
        release.add_project(project)

        assert release.count_artifacts() == 0

        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": project.organization.slug,
                "project_id_or_slug": project.slug,
                "version": release.version,
            },
        )

        self.login_as(user=self.user)

        response = self.client.post(
            url,
            {
                "name": "http://example.com/application.js",
                "header": "X-SourceMap: http://example.com",
                "file": SimpleUploadedFile(
                    "application.js", b"function() { }", content_type="application/javascript"
                ),
            },
            format="multipart",
        )

        assert release.count_artifacts() == 1

        assert response.status_code == 201, response.content
        assert response["X-Sentry-Deprecation-Date"] == (
            RELEASE_FILES_API_DEPRECATION_DATE.isoformat()
        )

        releasefile = ReleaseFile.objects.get(release_id=release.id)
        assert releasefile.name == "http://example.com/application.js"
        assert releasefile.ident == ReleaseFile.get_ident("http://example.com/application.js")
        assert releasefile.file.headers == {
            "Content-Type": "application/javascript",
            "X-SourceMap": "http://example.com",
        }

    def test_no_file(self) -> None:
        project = self.create_project(name="foo")

        release = Release.objects.create(organization_id=project.organization_id, version="1")
        release.add_project(project)

        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": project.organization.slug,
                "project_id_or_slug": project.slug,
                "version": release.version,
            },
        )

        self.login_as(user=self.user)

        response = self.client.post(
            url, {"header": "X-SourceMap: http://example.com"}, format="multipart"
        )

        assert response.status_code == 400, response.content

    def test_file_not_a_file(self) -> None:
        project = self.create_project(name="foo")

        release = Release.objects.create(organization_id=project.organization_id, version="1")
        release.add_project(project)

        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": project.organization.slug,
                "project_id_or_slug": project.slug,
                "version": release.version,
            },
        )

        self.login_as(user=self.user)

        response = self.client.post(url, {"file": "not-an-uploaded-file"}, format="multipart")

        assert response.status_code == 400, response.content

    def test_missing_name(self) -> None:
        project = self.create_project(name="foo")

        release = Release.objects.create(organization_id=project.organization_id, version="1")
        release.add_project(project)

        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": project.organization.slug,
                "project_id_or_slug": project.slug,
                "version": release.version,
            },
        )

        self.login_as(user=self.user)

        response = self.client.post(
            url,
            {
                "header": "X-SourceMap: http://example.com",
                # We can't use SimpleUploadedFile here, because it validates file names
                # and doesn't allow for empty strings.
                "file": ContentFile(
                    content=b"function() { }",
                    name="",
                ),
            },
            format="multipart",
        )

        assert response.status_code == 400, response.content

    def test_invalid_name(self) -> None:
        project = self.create_project(name="foo")

        release = Release.objects.create(organization_id=project.organization_id, version="1")
        release.add_project(project)

        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": project.organization.slug,
                "project_id_or_slug": project.slug,
                "version": release.version,
            },
        )

        self.login_as(user=self.user)

        response = self.client.post(
            url,
            {
                "name": "http://exa\tmple.com/applic\nati\ron.js\n",
                "header": "X-SourceMap: http://example.com/test.map.js",
                "file": SimpleUploadedFile(
                    "application.js", b"function() { }", content_type="application/javascript"
                ),
            },
            format="multipart",
        )

        assert response.status_code == 400, response.content

    def test_bad_headers(self) -> None:
        project = self.create_project(name="foo")

        release = Release.objects.create(organization_id=project.organization_id, version="1")
        release.add_project(project)

        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": project.organization.slug,
                "project_id_or_slug": project.slug,
                "version": release.version,
            },
        )

        self.login_as(user=self.user)

        response = self.client.post(
            url,
            {
                "name": "http://example.com/application.js",
                "header": "lol",
                "file": SimpleUploadedFile(
                    "application.js", b"function() { }", content_type="application/javascript"
                ),
            },
            format="multipart",
        )

        assert response.status_code == 400, response.content

        response = self.client.post(
            url,
            {
                "name": "http://example.com/application.js",
                "header": "X-SourceMap: http://example.com/\r\n\ntest.map.js\n",
                "file": SimpleUploadedFile(
                    "application.js", b"function() { }", content_type="application/javascript"
                ),
            },
            format="multipart",
        )

        assert response.status_code == 400, response.content

    def test_duplicate_file(self) -> None:
        project = self.create_project(name="foo")

        release = Release.objects.create(organization_id=project.organization_id, version="1")
        release.add_project(project)

        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": project.organization.slug,
                "project_id_or_slug": project.slug,
                "version": release.version,
            },
        )

        self.login_as(user=self.user)

        data = {
            "name": "http://example.com/application.js",
            "header": "X-SourceMap: http://example.com",
            "file": SimpleUploadedFile(
                "application.js", b"function() { }", content_type="application/javascript"
            ),
        }

        response = self.client.post(url, data, format="multipart")

        assert response.status_code == 201, response.content

        releasefile = ReleaseFile.objects.get(release_id=release.id)
        assert releasefile.name == "http://example.com/application.js"
        assert releasefile.file.headers == {
            "Content-Type": "application/javascript",
            "X-SourceMap": "http://example.com",
        }

        # Now upload it again!
        response = self.client.post(url, data, format="multipart")

        assert response.status_code == 409, response.content

    def test_release_shared_with_project_of_another_team(self) -> None:
        org = self.organization
        org.flags.allow_joinleave = False
        org.save()
        team = self.create_team(organization=org)
        project = self.create_project(teams=[team], organization=org)
        other_project = self.create_project(
            teams=[self.create_team(organization=org)], organization=org
        )
        release = self.create_release(project, additional_projects=[other_project])
        user = self.create_user()
        self.create_member(teams=[team], user=user, organization=org)
        self.login_as(user=user)

        url = reverse(
            "sentry-api-0-project-release-files",
            kwargs={
                "organization_id_or_slug": org.slug,
                "project_id_or_slug": project.slug,
                "version": release.version,
            },
        )
        response = self.client.post(
            url,
            {
                "name": "http://example.com/application.js",
                "file": SimpleUploadedFile(
                    "application.js", b"function() { }", content_type="application/javascript"
                ),
            },
            format="multipart",
        )

        assert response.status_code == 403, response.content
        assert release.count_artifacts() == 0
