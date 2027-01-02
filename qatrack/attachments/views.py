from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from qatrack.attachments.templatetags.attach_tags import (
    attachment_img,
    attachment_link,
)


def listable_attachment_tags(obj):
    """
    Return an html string containing links for each of the attachments for
    input object.  Images will be shown as hover images and other attachments will be
    shown as paperclip icons.

    The result is marked safe, because listable escapes anything that isn't.
    """
    items = []
    attachments = obj.attachment_set.all()
    label = mark_safe('<i class="fa fa-paperclip fa-fw" aria-hidden="true"></i>')
    img_label = mark_safe('<i class="fa fa-photo fa-fw" aria-hidden="true"></i>')
    for a in attachments:
        if a.is_image:
            img = attachment_img(a, klass="listable-image")
            items.append(
                format_html(
                    '<div class="hover-img"><a href="{}" target="_blank">{}<span>{}</span></a></div>',
                    a.attachment.url,
                    img_label,
                    img,
                )
            )
        else:
            items.append(attachment_link(a, label=label))

    return format_html_join(' ', '{}', ((item,) for item in items))
