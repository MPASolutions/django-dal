import os
import posixpath
import re
import urllib

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.views.generic import View
from django.views.static import serve


class BaseSendFileView(View):
    http_method_names = ["get"]

    def get(self, request, *args, **kwargs):
        _path = self.kwargs.get("path", None)
        if _path in ["", None]:
            raise Http404("Path is not sended")
        filepath = _path

        # custom rule (to increase in future)
        # The rules match the normalized path: "public/../docs/x" is "docs/x" and must not pass as public.
        # A path that normalization changes gets no rule and goes through the login and the permissions.
        rule_path, rule_path_stable = self.clear_path(filepath)
        for rule in settings.DJANGO_DAL_RULES:
            if "regex" in rule and rule_path_stable:
                pattern = re.compile(rule["regex"])
                if pattern.match(rule_path):
                    return self.serve(rule_path)

        # standard
        if not self.request.user.is_authenticated:
            return HttpResponse("Unauthorized", status=401)

        filepath, stable = self.clear_path(filepath)

        # Clean up given path to only allow serving files below document_root.
        if filepath and not stable:
            return HttpResponseRedirect(filepath)

        # check permissions
        _found = False
        for ct in ContentType.objects.all():
            Model = ct.model_class()
            if Model is not None and request.user.has_perm(
                "{}.view_{}".format(Model._meta.app_label, Model._meta.model_name)
            ):
                for field in Model._meta.fields:
                    if hasattr(field, "upload_to"):
                        if Model.objects.filter(**{field.name: _path}).exists():
                            _found = True

        if not _found:
            raise PermissionDenied("File not found or user has no enough permissions")

        return self.serve(filepath)

    def serve(self, filepath):
        if not settings.MEDIA_ROOT:
            # Con uno storage remoto i media non stanno su disco e questa rotta non puo' servirli.
            # Senza MEDIA_ROOT django.views.static.serve chiama posixpath.join(None, ...) e solleva
            # TypeError: la richiesta degenererebbe in 500 invece del 404 che le spetta.
            raise Http404("Media files are not served from the filesystem")
        # The served file must stay below MEDIA_ROOT once ".." are resolved
        media_root = os.path.abspath(settings.MEDIA_ROOT)
        fullpath = os.path.normpath(os.path.join(media_root, filepath))
        if os.path.commonpath([media_root, fullpath]) != media_root:
            raise Http404("File not found")
        return serve(self.request, filepath, document_root=settings.MEDIA_ROOT, show_indexes=False)

    def clear_path(self, filepath):
        filepath = posixpath.normpath(urllib.parse.unquote(filepath))
        filepath = filepath.lstrip("/")
        newpath = ""
        for part in filepath.split("/"):
            if not part:
                # Strip empty path components.
                continue
            drive, part = os.path.splitdrive(part)
            head, part = os.path.split(part)
            if part in (os.curdir, os.pardir):
                # Strip '.' and '..' in filepath.
                continue
            newpath = os.path.join(newpath, part).replace("\\", "/")
        return newpath, filepath == newpath

    def identify_path(self, filepath, re_path):
        regex = re.compile(re_path, re.I)
        match = regex.match(str(filepath))
        return bool(match)
