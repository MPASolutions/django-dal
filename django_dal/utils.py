from django.core.exceptions import PermissionDenied

from django_dal.params import cxpr


def check_permission(model, perm_name):
    """Verifica il permesso di modello dell'utente in contesto, se c'e' un utente.

    Fuori da una request (task, management command, migrazione) cxpr.user e' None e
    non si verifica nulla: e' voluto, altrimenti i processi batch non girerebbero.

    Il diniego e' una PermissionDenied, quindi Django risponde 403 ed e'
    intercettabile a monte. Prima veniva costruita una HttpResponse il cui setter di
    content sollevava AttributeError: il diniego arrivava come 500 e nessun
    `except PermissionDenied` poteva gestirlo.
    """
    if model is None:
        return
    if cxpr.user is None:
        return
    perm_code = f"{model._meta.app_label}.{perm_name}_{model._meta.model_name}"
    if not cxpr.user.has_perm(perm_code):
        raise PermissionDenied("403 Forbidden: permission {}, user {}".format(perm_code, cxpr.user))
