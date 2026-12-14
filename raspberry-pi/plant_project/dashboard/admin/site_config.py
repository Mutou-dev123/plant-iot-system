from django.contrib import admin


# 管理画面に表示するサイト名を設定する
admin.site.site_header = "ObserLeaf 管理画面"
admin.site.site_title = "ObserLeaf 管理サイト"
admin.site.index_title = "管理メニュー"

admin.site.index_template = "admin/dashboard/index.html"