import importlib
import json
from collections import OrderedDict
from contextvars import ContextVar, copy_context
from hashlib import md5

from django.conf import settings
from django.db import models
from django.utils.functional import LazyObject, empty


class ContextParam:
    """Declaration of a single context param.

    ``keep_on_switch`` marks a param that survives a context SWITCH, i.e. that
    ``ContextParams.run()`` carries into the copied context instead of leaving it
    to be reset to None.  It says nothing about ``set()`` / ``set_to_none()``: an
    explicit clear stays an explicit clear (request middleware, authentication,
    test teardown), and a param named in the dict passed to ``run()`` always wins.

    Off by default, because for most params the reset IS the point: dropping
    ``user`` is how code that runs work on behalf of a whole group (building a
    cache, for instance) avoids inheriting the permissions of whoever happened to
    trigger it.  Turn it on for params that describe WHERE the process is working
    rather than WHO is asking, e.g. the active tenant and its scope in a
    multi-tenant database: losing those does not widen a query, it makes it
    meaningless (every tenant's rows at once, or, inside a request where scoping
    is fail-closed, none at all).
    """

    def __init__(self, name, type, description, default=None, keep_on_switch=False):
        self.name = name
        self.type = type  # may be class or list of classes, e.g. AnonymousUser is not subclass of User
        self.description = description
        self.default = default
        self.keep_on_switch = keep_on_switch

    @property
    def types(self):
        """``type`` as a tuple of classes, whether it was given as a class, a list or a tuple."""
        if isinstance(self.type, (list, tuple)):
            return tuple(self.type)
        return (self.type,)


class ContextParams:
    #: List of ContextParam instances
    params = []

    def __init__(self):
        self.__dict__["vars"] = {}
        for param in self.params:
            self.__dict__["vars"][param.name] = ContextVar(param.name, default=param.default)

    def __getattr__(self, name):
        try:
            return self.__dict__["vars"][name].get()
        except KeyError:
            raise AttributeError

    def __setattr__(self, name, value):
        self.__dict__["vars"][name].set(value)

    def _get_param(self, name):
        for param in self.params:
            if param.name == name:
                return param
        raise Exception("Param {} does not exist in ContextParams".format(name))

    def set_defaults(self):
        """
        Reset to default values
        :return:
        """
        for name, variable in self.__dict__["vars"].items():
            param = self._get_param(name)
            self.__dict__["vars"][name].set(param.default)

    def set_to_none(self):
        """
        Set all params to None
        :return:
        """
        for name, variable in self.__dict__["vars"].items():
            self.__dict__["vars"][name].set(None)

    def get_from_request(self, request):
        return {}

    def set_from_request(self, request):
        self.set(self.get_from_request(request))

    def get_from_request_post(self, request):
        return {}

    def set_from_request_post(self, request):
        self.set_post(self.get_from_request_post(request))

    def _set(self, values):
        for name, value in values.items():
            param = self._get_param(name)  # raises exception if does not exist
            # e.g. request.user in middleware may LazyObject
            if isinstance(value, LazyObject) and hasattr(value, "_wrapped"):
                if value._wrapped is empty:
                    # not evaluated yet: _wrapped is still the sentinel
                    value._setup()
                value = value._wrapped
            if value is not None and not isinstance(value, param.types):
                raise Exception(
                    "Trying to set ContextParam {} to value {} of type {} which does not match param type {}".format(
                        name, value, type(value), param.type
                    )
                )
            self.__dict__["vars"][name].set(value)

    def set(self, values):
        self.set_to_none()
        self._set(values)

    def set_post(self, values):
        self._set(values)

    def get(self):
        vars = OrderedDict()
        for param in self.params:
            value = self.__dict__["vars"][param.name].get()
            vars[param.name] = value
        return vars

    def get_user(self):
        """
        If it has Django User defined get current user, AnonymousUser otherwise
        Returns: Django User
        """
        from django.contrib.auth.models import AbstractUser, AnonymousUser

        user = None
        for param in self.params:
            value = self.__dict__["vars"][param.name].get()
            if any(issubclass(klass, AbstractUser) for klass in param.types) and value is not None:
                if user is not None:
                    raise Exception("Cannot get cxpr user, multiple User params.")
                user = value
        return user if user else AnonymousUser()

    @staticmethod
    def get_user_group(user):
        if user is None:
            return None
        groups = user.groups.get_queryset()
        if len(groups) == 0:
            return None
        elif len(groups) == 1:
            return groups[0]
        raise Exception("User {} in more groups: {}".format(user.username, groups))

    # this is run in context copy
    @staticmethod
    def run_in_context(*args, **kwargs):
        # set params in context copy
        params = kwargs.pop("__context_params_to_set__")
        cxpr.set(params)
        function = kwargs.pop("__callable_to_run__")
        return function(*args, **kwargs)

    def _params_kept_on_switch(self, params):
        """Values of the ``keep_on_switch`` params not named in *params*, read from
        the CURRENT context so that ``run()`` can re-set them inside the copy."""
        return {
            param.name: self.__dict__["vars"][param.name].get()
            for param in self.params
            if param.keep_on_switch and param.name not in params
        }

    def run(self, params, function, *args, **kwargs):
        context = copy_context()
        # copy_context() copies the ContextVars, but run_in_context() then calls set(),
        # which resets every param to None before applying the ones given here. Params
        # declared keep_on_switch survive that reset; anything named in `params` wins.
        kwargs["__context_params_to_set__"] = {**self._params_kept_on_switch(params), **params}
        kwargs["__callable_to_run__"] = function
        return context.run(self.run_in_context, *args, **kwargs)

    def __str__(self):
        var_list = []
        for name, value in self.get().items():
            var_list.append("{}={}".format(name, value))
        return "{}({})".format(self.__class__.__name__, ", ".join(var_list))

    def __repr__(self):
        return self.__str__()

    def get_checksum(self):
        md = md5()
        for param in self.params:
            value = self.__dict__["vars"][param.name].get()
            if isinstance(value, (int, str, type(None))):
                string = str(value)
            elif isinstance(value, models.Model):
                string = str(value.pk)
            else:
                raise Exception("Cxpr checksum unsupported type: {}".format(type(value)))
            md.update(string.encode("utf-8"))
        return md.hexdigest()

    def describe(self):
        variables = []
        for param in self.params:
            value = self.__dict__["vars"][param.name].get()
            variables.append(
                "{}: {} ({}, type={}, default={})".format(
                    param.name, value, param.description, param.type, param.default
                )
            )

        return "\n".join(variables)

    @staticmethod
    def get_class_path(klass):
        """Return the full name of the given object using its module and qualified class names."""
        # Ref: https://stackoverflow.com/a/66508248/
        module_name, class_name = klass.__module__, klass.__qualname__
        if module_name in (None, str.__class__.__module__):
            return class_name
        return module_name + "." + class_name

    def get_values_json_str(self):
        """
        Returns:
            JSON string which may be parsed by parse_values_json_str()
        """
        variables = []
        for param in self.params:
            value = self.__dict__["vars"][param.name].get()
            if isinstance(value, models.Model):
                value = value.pk
            variables.append({"name": param.name, "value": value})
        return json.dumps(variables, sort_keys=True)

    @staticmethod
    def get_class(class_path):
        module_path, name = class_path.rsplit(".", 1)
        module = importlib.import_module(module_path)
        return getattr(module, name)

    def set_values_json_str(self, json_str):
        """
        Returns:
            Parse and set JSON string produced by get_values_json_str()
        """
        variables = json.loads(json_str)
        values = {}
        for variable in variables:
            param = self._get_param(variable["name"])
            value = variable["value"]
            model = next((klass for klass in param.types if issubclass(klass, models.Model)), None)
            if value is not None and model is not None:
                value = model.objects.get(pk=value)
            values[variable["name"]] = value
        self.set(values)


# Proxy pattern from
# http://jtushman.github.io/blog/2014/05/02/module-properties/
class ModuleProperty(object):

    def __init__(self, get_property_function):
        # stored in __dict__ directly, __setattr__ forwards to the context params
        self.__dict__["function"] = get_property_function

    def __getattr__(self, name):
        # execute function and get its attribute
        return getattr(self.function(), name)

    def __setattr__(self, name, value):
        # `cxpr.user = x` must set the context var, not shadow it with an attribute of the proxy
        setattr(self.function(), name, value)

    def __str__(self):
        return str([(i.name, getattr(self, i.name)) for i in self.params])


@ModuleProperty
def cxpr():
    return get_context_params()


# Context params global instance
context_params = None


def get_context_params():
    global context_params
    if not context_params:
        # import project
        if hasattr(settings, "CONTEXT_PARAMS"):
            context_params = ContextParams.get_class(settings.CONTEXT_PARAMS)()
        else:
            context_params = ContextParams()
    return context_params
