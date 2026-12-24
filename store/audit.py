from .models import Activity


def log(actor, kind, body, name="System"):
    Activity.objects.create(actor=actor, actor_name=(actor.name if actor else name)[:100], kind=kind, body=body)
