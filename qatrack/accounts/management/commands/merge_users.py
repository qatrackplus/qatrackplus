from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from qatrack.accounts.backends import differs_only_in_case
from qatrack.accounts.merge import already_merged, merge_users


class Command(BaseCommand):
    help = (
        'Move records, groups and permissions from DUPLICATE to KEEP, then rename and deactivate DUPLICATE. '
        'Back up the database first. There is no automatic undo.'
    )

    def add_arguments(self, parser):
        parser.add_argument('keep', metavar='KEEP')
        parser.add_argument('duplicate', metavar='DUPLICATE')
        parser.add_argument('--ids', action='store_true', help='Look up accounts by numeric ID instead of username.')
        parser.add_argument('--dry-run', action='store_true', help='Preview all changes and roll them back.')
        parser.add_argument('--no-input', action='store_true', help='Skip confirmation.')
        parser.add_argument('--allow-inactive-keep', action='store_true', help='Allow the kept account to be inactive.')

    def get_user(self, value, ids):
        try:
            if ids:
                return User.objects.get(pk=int(value))
            user = User.objects.get(username=value)
            if user.username == value:
                return user
        except (User.DoesNotExist, ValueError, OverflowError):
            pass
        raise CommandError(f'No account found for {"ID" if ids else "username"} {value!r}.')

    def report(self, result):
        if not result.moved:
            self.stdout.write('No records to move.')
        for label, count in result.moved.items():
            self.stdout.write(f'{label}: {count}')
        for label, count, reason in result.not_moved:
            self.stdout.write(f'Not moved: {label}: {count}. {reason}')
        self.stdout.write(f'Groups gained: {", ".join(result.groups) or "none"}')
        self.stdout.write(f'Permissions gained: {", ".join(result.permissions) or "none"}')
        self.stdout.write(f'Deactivate and rename {result.old_username} to {result.new_username}.')

    def handle(self, *args, **options):
        keep = self.get_user(options['keep'], options['ids'])
        duplicate = self.get_user(options['duplicate'], options['ids'])
        for role, user in [('KEEP', keep), ('DUPLICATE', duplicate)]:
            self.stdout.write(
                f'{role}: {user.username} (ID {user.pk}, {user.email}, active={user.is_active}, '
                f'staff={user.is_staff}, superuser={user.is_superuser})'
            )
        if already_merged(duplicate):
            self.stdout.write('Nothing to do. The duplicate has already been merged.')
            return

        self.stdout.write(self.style.WARNING('Back up the database before merging. There is no automatic undo.'))
        if duplicate.is_staff or duplicate.is_superuser:
            self.stdout.write(self.style.WARNING('Staff and superuser flags are not copied.'))
        if not differs_only_in_case(keep.username, duplicate.username):
            self.stdout.write('Rename KEEP to the directory username after merging if it differs beyond letter case.')

        allow_inactive = options['allow_inactive_keep']
        try:
            if options['dry_run'] or not options['no_input']:
                self.stdout.write('Dry run. No changes saved.')
                self.report(merge_users(keep, duplicate, dry_run=True, allow_inactive_keep=allow_inactive))
                if options['dry_run']:
                    return
                if input('Type "yes" to merge these accounts: ') != 'yes':
                    self.stdout.write('Cancelled.')
                    return

            result = merge_users(keep, duplicate, allow_inactive_keep=allow_inactive)
        except ValueError as error:
            raise CommandError(str(error)) from error
        self.report(result)
        self.stdout.write(self.style.SUCCESS(f'Merged {result.old_username} into {keep.username}.'))
