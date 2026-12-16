"""Fixed routes. A mail item belongs to exactly one product."""
from enum import Enum

FOLDER = "PatchInbox"
ASIA_FOLDER = "RegionalPatchInbox"


class Site(Enum):
    QA4 = ("lab.example.invalid", ("labaos", "labios", "labpc"))
    QA1 = ("dev.example.invalid", ("devaos", "devios", "devpc"))
    ASIA = ("regional.example.invalid", ("standard","partner"))

    @property
    def host(self):
        return self.value[0]

    @property
    def clients(self):
        return self.value[1]

    @property
    def origin(self):
        return "https://"+self.host

    @property
    def url(self):
        return self.origin+"/Version"

    @property
    def target(self):
        return "PatchDeskDemo/"+self.name+"/Version/"+self.host

    @property
    def project(self):
        return "sample_region" if self is Site.ASIA else "sample_app"

    @property
    def folder(self):
        return ASIA_FOLDER if self is Site.ASIA else FOLDER

    @property
    def display(self):
        return "ASIA QA1" if self is Site.ASIA else self.name


QA4,QA1,ASIA=Site.QA4,Site.QA1,Site.ASIA
OPTIONS={"QA4":(QA4,), "QA1":(QA1,), "둘 다 (QA1 + QA4)":(QA1,QA4),
         "ASIA QA1":(ASIA,), "QA4 + ASIA":(QA4,ASIA), "QA1 + ASIA":(QA1,ASIA),
         "QA1 + QA4 + ASIA":(QA1,QA4,ASIA)}


def scope_of(sites):
    if sites not in OPTIONS.values():
        raise ValueError("허용된 대상 서버를 선택하세요.")
    return " + ".join(s.display for s in sites)


def routes(sites):
    scope_of(sites)
    return {folder:tuple(s for s in sites if s.folder==folder) for folder in dict.fromkeys(s.folder for s in sites)}


def project_for(client):
    return "sample_region" if client in ASIA.clients else "sample_app"


def client_label(client):
    if client in ASIA.clients:
        return client
    return {"aos":"AOS","ios":"iOS","pc":"PC"}[client[3:]]
