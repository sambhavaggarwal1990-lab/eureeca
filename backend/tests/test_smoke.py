from tests.helpers import *


def test_full_happy_path(client, admin_token):
    teacher = approved_teacher(client, admin_token)
    c = make_class(client, teacher)
    assert c["status"] == "published"
    stu = verified_student(client)
    res = book_and_pay(client, stu, c["id"])
    assert res["outcome"] == "confirmed"
    assert res["booking"]["status"] == "confirmed"
