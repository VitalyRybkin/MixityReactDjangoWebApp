from core.api.routing import ApiRoute


class NotificationRoutes:
    LIST = ApiRoute("", "notification_list")
    UNREAD_COUNT = ApiRoute("unread-count/", "notification_unread_count")
    READ = ApiRoute("<int:pk>/read/", "notification_read")
    READ_ALL = ApiRoute("read-all/", "notification_read_all")
