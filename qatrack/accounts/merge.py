"""Combine account references without deleting either user."""

import re
from dataclasses import dataclass, field

from django.apps import apps
from django.contrib.auth.models import User
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import UniqueConstraint

NOT_MOVED = {
    'authtoken.Token': 'Moving an API token would give its holder access to the kept account.',
}


@dataclass
class MergeResult:
    old_username: str
    new_username: str
    groups: list[str]
    permissions: list[str]
    moved: dict[str, int] = field(default_factory=dict)
    not_moved: list[tuple[str, int, str]] = field(default_factory=list)


def already_merged(user):
    return not user.is_active and bool(re.search(rf'\.merged-{user.pk}(?:-\d+)?\Z', user.username))


def _merged_username(user):
    limit = User._meta.get_field('username').max_length
    suffix = f'.merged-{user.pk}'
    number = 0
    while True:
        ending = f'{suffix}-{number}' if number else suffix
        candidate = user.username[: limit - len(ending)] + ending
        # SQLite only folds ASCII. Check names with this ASCII suffix in
        # Python as well, including any non-ASCII letters in the prefix.
        names = User.objects.filter(username__iendswith=ending).values_list('username', flat=True)
        if not User.objects.filter(username__iexact=candidate).exists() and not any(
            name.lower() == candidate.lower() for name in names
        ):
            return candidate
        number += 1


def _references():
    # Hidden reverse relations include both related_name='+' and M2M through tables.
    for relation in User._meta.get_fields(include_hidden=True):
        if relation.auto_created and (relation.one_to_many or relation.one_to_one):
            yield relation.field, {}

    user_type = ContentType.objects.get_for_model(User)
    for model in apps.get_models():
        for relation in model._meta.private_fields:
            if isinstance(relation, GenericForeignKey):
                yield model._meta.get_field(relation.fk_field), {relation.ct_field: user_type}


def _unique_keys(field):
    opts = field.model._meta
    if field.unique:
        yield (field.name,)
    for key in opts.unique_together:
        if field.name in key:
            yield key
    for constraint in opts.constraints:
        if isinstance(constraint, UniqueConstraint) and field.name in constraint.fields:
            yield constraint.fields


def _move_references(field, scope, keep, duplicate, result):
    model = field.model
    label = f'{model._meta.label}.{field.name}'
    rows = model._base_manager.filter(**scope, **{field.attname: duplicate.pk})
    if model._meta.label in NOT_MOVED:
        # A token's primary key is itself a secret. Only report the count.
        if count := rows.count():
            result.not_moved.append((label, count, NOT_MOVED[model._meta.label]))
        return

    target = {field.attname: keep.pk}
    keys = [[model._meta.get_field(name).attname for name in key] for key in _unique_keys(field)]
    if not keys:
        count = rows.update(**target)
    else:
        # Check the complete key, including NULLs (which SQL Server treats as
        # equal). Move one at a time so later rows see earlier moves too.
        count = skipped = 0
        for row in rows.order_by('pk').values():
            row.update(target)
            for columns in keys:
                if model._base_manager.filter(**{col: row[col] for col in columns}).exists():
                    skipped += 1
                    break
            else:
                count += rows.filter(pk=row[model._meta.pk.attname]).update(**target)
        if skipped:
            result.not_moved.append((label, skipped, 'The kept account already has a row with the same unique key.'))
    if count:
        result.moved[label] = count


@transaction.atomic
def merge_users(keep, duplicate, dry_run=False, allow_inactive_keep=False):
    """Reassign the duplicate's records and retire its username in one transaction."""
    if keep.pk == duplicate.pk:
        raise ValueError('Cannot merge an account into itself.')

    # Lock in a consistent order and check the current state, including on a
    # second submission of the same preview.
    users = User.objects.select_for_update().filter(pk__in=[keep.pk, duplicate.pk]).order_by('pk').in_bulk()
    if len(users) != 2:
        raise ValueError('Both accounts must exist.')
    keep, duplicate = users[keep.pk], users[duplicate.pk]
    if not keep.is_active and not allow_inactive_keep:
        raise ValueError('The account to keep is inactive.')
    if already_merged(duplicate):
        raise ValueError('The duplicate account has already been merged.')

    groups = duplicate.groups.exclude(pk__in=keep.groups.all())
    permissions = duplicate.user_permissions.exclude(pk__in=keep.user_permissions.all())
    result = MergeResult(
        old_username=duplicate.username,
        new_username=_merged_username(duplicate),
        groups=sorted(groups.values_list('name', flat=True)),
        permissions=sorted(
            f'{p.content_type.app_label}.{p.codename}' for p in permissions.select_related('content_type')
        ),
    )
    for reference, scope in _references():
        _move_references(reference, scope, keep, duplicate, result)

    duplicate.username = result.new_username
    duplicate.is_active = False
    duplicate.save(update_fields=['username', 'is_active'])
    if dry_run:
        transaction.set_rollback(True)
    return result
