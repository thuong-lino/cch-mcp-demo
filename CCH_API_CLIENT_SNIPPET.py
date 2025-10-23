import logging
import requests
import base64
from datetime import timedelta, datetime
import time
import configparser
from django.conf import settings
from .exceptions import CCH_ClientNotFound, CCH_CreateClientError
from.enum_codes import *
from apps.core.models import TrackUsedID, UpdateHistory
from apps.SFDC.constants import *
from apps.core.utils import transform_to_fit_client_type

RATE_LIMIT = 1.5
logger = logging.getLogger('apps')
config_name = settings.BASE_DIR / f'CF_Warehouse\config.cfg'
dt_format = '%Y-%m-%d %H:%M:%S'
config = configparser.ConfigParser()
config.read([config_name])
cch_settings = config['cch']
DEFAULT_EGM_PARTNER = 'bf626c90-ecd6-472c-9afe-dd471f099f9d'  # Tran, Steven

def cch_staffname_to_sf_staffname(name):
    splited_name = str(name).split(', ')
    if len(splited_name) == 2:
        name = ' '.join(splited_name[::-1])
    else:
        return name
    for sf_user_name, cch_staff_name in MANUAL_STAFF_MAPPING.items():
        if name == cch_staff_name:
            name = sf_user_name
            break
    return name


def base64_encode(client_id, client_secret):
    string = client_id + ':' + client_secret
    m_bytes = string.encode('ascii')
    base64_bytes = base64.b64encode(m_bytes)
    return base64_bytes.decode('ascii')


def refresh_new_token(config, refresh_token):
    cch_settings = config['cch']
    # logger.info(f'Refreshing CCH token: {refresh_token}')
    client_id = cch_settings['client_id']
    client_secret = cch_settings['client_secret']
    url = "https://login.cchaxcess.com/ps/auth/v1.0/core/connect/token"
    payload = {
        "refresh_token": refresh_token,
        "redirect_url": "https://oauth.pstmn.io/v1/browser-callback",
        "grant_type": 'refresh_token',
    }
    headers = {
        'Content-Type': 'application/x-www-form-urlencoded',
        'Authorization': f'Basic {base64_encode(client_id, client_secret)}',
        'IntegratorKey': cch_settings['integrator_key']
    }
    res = requests.post(url, headers=headers, data=payload)
    if res.status_code == 200:
        data = res.json()
        expires_in = data['expires_in']
        expired_in = (timedelta(seconds=int(expires_in)) +
                      datetime.now()).strftime(dt_format)
        # logger.info(f'Successul refresh token! expried in: {expired_in}')
        # logger.info(f"New refresh token: {data['refresh_token']}")
        with open(config_name, 'w') as f:
            config.set('cch', 'refresh_token', data['refresh_token'])
            config.set('cch', 'access_token', data['access_token'])
            config.set('cch', 'expired_in', expired_in)
            config.write(f)
        # logger.info(f'Cached token to "config.cfg"')
        return data['access_token']
    raise ValueError('Could not access CCH API')    


def get_access_token(config):
    # logger.info(f'### CCH AUTHENTICATING...')
    cch_settings = config['cch']
    refresh_token = cch_settings['refresh_token']
    access_token = cch_settings['access_token']
    expired_in = cch_settings['expired_in']
    if expired_in != '' and expired_in != None:
        expired_in = datetime.strptime(expired_in, dt_format)
        if datetime.now() <= expired_in:
            # logger.info(
            #     f'Found a CCH Access Token: ...{access_token[-4:]} valid unil {expired_in}')
            return access_token
    return refresh_new_token(config, refresh_token)





class CCH_API(requests.Session):
    URLs_UpdateClient = {
        'Partnership': "https://api.cchaxcess.com/api/ClientService/v1.0/Client/Partnership",
        'Individual': "https://api.cchaxcess.com/api/ClientService/v1.0/Client/Individual",
        'Corporation': "https://api.cchaxcess.com/api/ClientService/v1.0/Client/Corporate",
        'Fiduciary': "https://api.cchaxcess.com/api/ClientService/v1.0/Client/Fiduciary",
        'ExemptOrganization': 'https://api.cchaxcess.com/api/ClientService/v1.0/Client/ExemptOrganization',
        'SoleProprietorship': "https://api.cchaxcess.com/api/ClientService/v1.0/Client/SoleProprietorship",
        'EmployeePlan': "https://api.cchaxcess.com/api/ClientService/v1.0/Client/EmployeePlan",
        'Other': 'https://api.cchaxcess.com/api/ClientService/v1.0/Client/Custom'
    }
    CLIENT_TYPE_CODE_URL = {
        'PR': "https://api.cchaxcess.com/api/ClientService/v1.0/Client/Partnership",
        'IN': "https://api.cchaxcess.com/api/ClientService/v1.0/Client/Individual",
        'CR': "https://api.cchaxcess.com/api/ClientService/v1.0/Client/Corporate",
        'FD': "https://api.cchaxcess.com/api/ClientService/v1.0/Client/Fiduciary",
        'EX': 'https://api.cchaxcess.com/api/ClientService/v1.0/Client/ExemptOrganization',
        'SP': "https://api.cchaxcess.com/api/ClientService/v1.0/Client/SoleProprietorship",
        'EP': "https://api.cchaxcess.com/api/ClientService/v1.0/Client/EmployeePlan",
        'OT': 'https://api.cchaxcess.com/api/ClientService/v1.0/Client/Custom'
    }

    def request(self, method, url, **kwargs) -> requests.Response:
        MAX_ATTEMPT = 5
        att = 0
        time.sleep(RATE_LIMIT)
        now = datetime.now()
        token_expired_in = datetime.strptime(
            cch_settings['expired_in'], '%Y-%m-%d %H:%M:%S')
        if now + timedelta(minutes=5) >= token_expired_in:
            refresh_new_token(config, cch_settings['refresh_token'])
        self.headers.update({
            "Content-Type": "application/json",
            "Authorization": "Bearer " + get_access_token(config),
            "IntegratorKey": config['cch']['integrator_key']
        })
        # _old = _old_data = kwargs.pop('_old', '')
        while att <= MAX_ATTEMPT:
            try:
                res = super().request(method, url, **kwargs)
                if res.status_code == 429:
                    time.sleep(35)
                    continue
                break
            except ConnectionError:
                pass
            att += 1

        return res
    
    def _split_practice_code(self, practice_code):
        if practice_code == None or practice_code == '':
            return None, None
        if '.' in practice_code:
            return practice_code.split('.')
        else:
            return practice_code, None
    def _create_CCH_client(self, client_type, payload, new_id):
            """raise CCH_CreateClientError"""
            logger.info(f'Creating CCH Client with type "{client_type}"')
            url = self.URLs_UpdateClient.get(client_type)
            res = self.request('POST', url, json=payload)
            if res.status_code == 200:
                try:
                    json_res = res.json()
                    ErrorLevel = json_res['ErrorReport']['Details'][0]['ErrorLevel']
                    ErrorType = json_res['ErrorReport']['Details'][0]['ErrorType']
                    SucceededRecordCount = json_res['SucceededRecordCount']
                    Messages = str(json_res['ErrorReport']
                                ['Details'][0]['Messages'][0]['ErrorDescription'])
                    if SucceededRecordCount != 0:  # success
                        # logger.info(f'### Updated client\'s {entity}')
                        client_id = json_res['ErrorReport']['Details'][0]['ClientId']
                        client_subid = json_res['ErrorReport']['Details'][0]['SubId']
                        client_guid = json_res['ErrorReport']['Details'][0]['Guid']
                        logger.info(
                            f'SUCCESS!!! New Client ID.sub-ID: "{client_id}.{client_subid}"')
                        return {
                            "ClientId": client_id,
                            "SubId": client_subid,
                            "Guid": client_guid
                        }
                        
                        # NOTE_SUBJECT = f'{entity} updated on {now.strftime("%m.%d.%Y")}'

                        # NOTE_TEXT = f"Old {entity}:\n{_old}\nNew {entity}:\n{new_data}"
                        # create_CCH_client_note(client_guid, NOTE_SUBJECT, NOTE_TEXT)
                    else:
                        logger.error(f'Fail to create CCH client. ({res.text})')
                        raise CCH_CreateClientError(str(Messages))
                except CCH_CreateClientError as e:
                    raise e
                except Exception as err:
                    logger.error(err)
                    print(str(err))

                    #     f'### Error when updating client\'s {entity}')
                    # logger.error(res.text)
                    raise CCH_CreateClientError(f'Unknown error when creating client ({err})')
            elif res.status_code == 500:
                logger.error(f'Payload:\n [{payload}]')
                logger.error(f'[{res.status_code}] [{res.text}]')
                
            raise CCH_CreateClientError(f'Unknown error when creating client')

    def create_CCH_client(self, client_type, payload, new_id):
        """raise CCH_CreateClientError"""
        logger.info(f'Creating CCH Client with type "{client_type}"')
        url = self.URLs_UpdateClient.get(client_type)
        res = self.request('POST', url, json=payload)
        if res.status_code == 200:
            try:
                json_res = res.json()
                ErrorLevel = json_res['ErrorReport']['Details'][0]['ErrorLevel']
                ErrorType = json_res['ErrorReport']['Details'][0]['ErrorType']
                SucceededRecordCount = json_res['SucceededRecordCount']
                Messages = str(json_res['ErrorReport']
                            ['Details'][0]['Messages'][0]['ErrorDescription'])
                if SucceededRecordCount != 0:  # success
                    # logger.info(f'### Updated client\'s {entity}')
                    client_id = json_res['ErrorReport']['Details'][0]['ClientId']
                    client_subid = json_res['ErrorReport']['Details'][0]['SubId']
                    client_guid = json_res['ErrorReport']['Details'][0]['Guid']
                    logger.info(
                        f'SUCCESS!!! New Client ID.sub-ID: "{client_id}.{client_subid}"')
                    if new_id:
                        TrackUsedID.update_lastest_id(client_id)
                    return {
                        "ClientId": client_id,
                        "SubId": client_subid,
                        "Guid": client_guid
                    }
                    
                    # NOTE_SUBJECT = f'{entity} updated on {now.strftime("%m.%d.%Y")}'

                    # NOTE_TEXT = f"Old {entity}:\n{_old}\nNew {entity}:\n{new_data}"
                    # create_CCH_client_note(client_guid, NOTE_SUBJECT, NOTE_TEXT)
                else:
                    logger.error(f'Fail to create CCH client. ({res.text})')
                    raise CCH_CreateClientError(str(Messages))
            except CCH_CreateClientError as e:
                raise e
            except Exception as err:
                logger.error(err)
                print(str(err))

                #     f'### Error when updating client\'s {entity}')
                # logger.error(res.text)
                raise CCH_CreateClientError(f'Unknown error when creating client ({err})')
        elif res.status_code == 500:
            logger.error(f'Payload:\n [{payload}]')
            logger.error(f'[{res.status_code}] [{res.text}]')
            
        raise CCH_CreateClientError(f'Unknown error when creating client')
    
    def get_firm_client_custom_type(self):
        url = 'https://api.cchaxcess.com/api/FirmService/v1.0/Firm/FirmCustomClientTypes'
        res = self.request('get', url)
        try:
            data = res.json()
            return {d['Name']: d['Guid']for d in data}
        except Exception as err:
            logger.error(err)
            return {'Other': '352c06d0-07f3-46a2-bae4-332e400a1109', 'Project - DO NOT USE': '463d4986-8d10-4338-8d46-9dca6e29d9c1', 'Vendor - DO NOT USE': '78180b25-3e2d-4218-820d-9da45665b4c2', 'Accounting': 'd1ae7f5d-1009-4e7c-b374-1fa05a3c5ffb',
                           'Consulting/Research': 'd14efe59-7d1d-40e4-ac11-096178725a8b', 'Assurance': '063b5c0d-3db4-40a1-934a-8d6a33529586', 'Advisory': 'ee3fe698-9f1a-4b11-b594-e901073afce1', 'Technology Advisory': '0634942e-b40f-441c-9648-4ac64a384bc3'}

    def search_client(self, filters: list) -> list[dict]:
        """raise ValidationError with message "Client Not Found" """
        url = 'https://api.cchaxcess.com/api/ClientService/v1.0/Client'
        params = {
            'action': 'Search'
        }
        payload = {
            "Filters": filters,
            # [
            # {
            #     "Field": 1514,
            #     "Operator": 0,
            #     "Value": "C00016",
            #     "AndOr": 0
            # }
            # ],
            "SortParamAndOrder": {
                "Order": 0,
                "SortParamArray": [
                    0
                ]
            },
            "PageIndex": 1,
            "PageSize": 500,
            "RecordCountRequired": True
        }

        res = self.request('POST', url, params=params, json=payload)
        if res.status_code == 200:
            data = res.json() or {}

            client_list = data.get('ClientList', [])
            count = data.get('TotalRecordCount', 0)
            if count == 0:
                raise CCH_ClientNotFound('Existing Client Not Found')
            return client_list
        raise CCH_ClientNotFound('Existing Client Not Found')
    
    def get_all_clients(self):
        all_clients = []
        page_size = 500
        page_index = 1
        data = {
            "PageSize": page_size,
            "PageIndex": page_index,
            "Filters": [
            {
                "Field": 1534,
                "Operator": 2,
                "Value": "2024-12-31 00:00:00",
                "AndOr": 0
            }
        ],
        }
        url = 'https://api.cchaxcess.com/api/ClientService/v1.0/Client?action=Search'
        res =  self.request("post",url, json=data)

        if res.status_code != 200:
            logger.error(f"Error: {res.status_code} - {res.text}")
            return all_clients

        while len(res.json()['ClientList']) > 0:
            all_clients.extend(res.json()['ClientList'])
            page_index += 1
            data.update({"PageIndex": page_index})
            res = self.request('post', url, json=data)
        logger.info(f"Total clients: {len(all_clients)}")
        return all_clients
    

    def get_client_list_by_clientid(self, client_id):
        clients = self.search_client([
            {
                "Field": 1514,  # ClientID
                "Operator": 0,  # equals to
                "Value": client_id,
                "AndOr": 0
            }
        ])
        return clients

    def get_all_staffs(self):
        url = 'https://api.cchaxcess.com/api/StaffService/v1.0/Staff/GetAllStaffForLookUp'
        # res = requests.get(url, headers=headers)
        res = self.request('get', url)
        if res.status_code == 200:
            try:
                data = res.json()
                staffs_lookup = {staff['Name']: staff['Guid']
                                 for staff in data}
                return staffs_lookup
            except Exception as err:
                logger.exception(err)
        else:
            logger.error(f'{res.status_code} {res.text}')
        raise

    def create_workflow_task(self, payload: dict):
        logger.info(f'Creating workflow task [{payload}]')
        # sample_payload = {
        #     "taskType": "Tax - 1040 Individual",
        #     "taskDescription": "Testing purpose",
        #     "accountNumber": "SF00001.0001"
        # }
        res = self.request(
            'post', 'https://api.cchaxcess.com/vnext/Task/', json=payload)
        if res.status_code == 201:
            logger.info('Successfully created corressponsding Workflow task')
            return res.json()
        else:
            logger.warning(f'Can not create Workflow Task ({res.text}\n{payload}')
            raise Exception(res.text)


    def get_task_types(self):
        """dict 
        {"1040": "Tax - 1040 Individual", "1041": "Tax - 1041 Fiduciary", ...}
        """
        res = self.request(
            'get', 'https://api.cchaxcess.com/vnext/Firm/tasktypes')
        if res.status_code == 200:
            data = res.json() or {}

            task_types = {task['taskCode']: task['taskName'] for task in data}
            return task_types
        raise Exception('Failed to get Workflow firm task types')

    def get_firm_primary_service_types(self) -> dict:
        """
        dict <Name>:<Guid>
        """
        res = self.request(
            'get', 'https://api.cchaxcess.com/api/FirmService/v1.0/Firm/FirmPrimaryServiceTypes')
        if res.status_code == 200:
            data = res.json() or {}

            service_types = {type['Name']: type['Guid'] for type in data}
            return service_types
        raise Exception('Failed to get Firm Primary Service Types')

    def get_staffs_for_lookup(self) -> dict:
        """
        dict <Staff Name>:<Guid>
        """
        res = self.request(
            'get', 'https://api.cchaxcess.com/api/StaffService/v1.0/Staff/GetAllStaffForLookUp')
        if res.status_code == 200:
            data = res.json() or {}

            staffs = {type['Name']: type['Guid'] for type in data}
            formated_staff = {}
            for name, guid in staffs.items():
                splited_name = str(name).split(', ')
                if len(splited_name) == 2:
                    reversed_name = ' '.join(splited_name[::-1])
                    formated_staff[reversed_name] = guid
                else:
                    formated_staff[name] = guid
            for user, staff in MANUAL_STAFF_MAPPING.items():
                if staff in formated_staff:
                    formated_staff[user] = formated_staff.pop(staff)
            
            return formated_staff
        raise Exception('Failed to get Staff Data')
    def get_staff_details(self, staff_guid):
        url = f'https://api.cchaxcess.com/api/StaffService/v1.0/Staff?id={staff_guid}'
        res = self.request('get', url)
        if res.status_code == 200:
            return res.json()
        raise Exception('Failed to get Staff Data')
    def get_mapped_staff(self) -> dict:
        """
        dict <Staff Name>:<Guid>
        """
        res = self.request(
            'get', 'https://api.cchaxcess.com/api/StaffService/v1.0/Staff/GetAllStaffForLookUp')
        if res.status_code == 200:
            data = res.json() or {}

            staffs = {type['Name']: type['Guid'] for type in data}
            formated_staff = {}
            for name, guid in staffs.items():
                splited_name = str(name).split(', ')
                if len(splited_name) == 2:
                    reversed_name = ' '.join(splited_name[::-1])
                    formated_staff[reversed_name] = name
                else:
                    formated_staff[name] = name
            for user, staff in MANUAL_STAFF_MAPPING.items():
                if staff in formated_staff:
                    formated_staff[user] = formated_staff.pop(staff)
            
            return formated_staff
        raise Exception('Failed to get Staff Data')
    def get_cch_staffs(self) -> dict:
        """
        dict <Staff, Name>:<Guid>
        """
        res = self.request(
            'get', 'https://api.cchaxcess.com/api/StaffService/v1.0/Staff/GetAllStaffForLookUp')
        if res.status_code == 200:
            data = res.json() or {}

            staffs = {type['Name']: type['Guid'] for type in data}
            
            return staffs
        raise Exception('Failed to get Staff Data')

    def assign_client_staff_assignments(self, payload):
        res = self.request('post', 'https://api.cchaxcess.com/api/ClientService/v1.0/Client/ManageClientResponsibleStaffAssignments', json=payload)
        try:
            data = res.json()
            CRS_res = data['ClientResponsibleStaffAssignmentResponse']
            if len(CRS_res) == 0: #sucess
                logger.info('Assgined')

            else:
                CRS_message = CRS_res[0]['ClientResponsibleStaffAssignments'][0]
                error_messages = CRS_message['ErrorDetails']
                logger.warning(error_messages)
        except Exception as err:
            raise err
    def get_client_assignment_lookup(self):
        url = 'https://api.cchaxcess.com/api/FirmService/v1.0/Firm/FirmClientStaffAssignments'
        res = self.request('get', url)
        if res.status_code == 200:
            try:
                data = res.json()
                lookup = {d['Name']: d['Guid'] for d in data}
                return lookup
            except Exception as err:
                logger.exception(err)
        raise Exception('Failed to get Client Assignment Lookup')
    def get_current_client_assginments(self, client_guid):
        url = f'https://api.cchaxcess.com/api/ClientService/v1.0/Client/{client_guid}/ResponsibleStaffs'
        res = self.request('get', url)
        if res.status_code == 200:
            try:
                data = res.json()
                
                return data
            except Exception as err:
                logger.exception(err)
        raise Exception(f'Failed to get Current Client Assignment for {client_guid}')
    def update_client_staff_assignment(self, client_guid, assignments):
        """
        assignment: {
            "label": "staff"
        }
        return update messages
        raise ValueError
        """
        url = 'https://api.cchaxcess.com/api/ClientService/v1.0/Client/ManageClientResponsibleStaffAssignments'
        payload = {
        "ClientResponsibleStaffAssignmentRequestObject": [{
            "ClientGuid": client_guid,
            "ClientResponsibleStaffAssignments": [
                {
                "ResponsibleStaffGuid": staff_guid,
                "ResponsibleStaffLabelGuid": label_guid,
                state: True,
                "TimeStamp": time_stamp
                }
            for label_guid, staff_guid, time_stamp, state in assignments ]
        }]
        }
        res = self.request('post',url, json=payload)
        if res.status_code == 200:
            try:
                data = res.json()
                logger.info(data)
                CRS_res = data['ClientResponsibleStaffAssignmentResponse']
                if len(CRS_res) == 0: #sucess
                    logger.info('Updated Client Assginments')
                    return 'Updated'
                else:
                    CRS_message = CRS_res[0]['ClientResponsibleStaffAssignments'][0]
                    error_messages = CRS_message['ErrorDetails']
                    logger.warning(error_messages)
                    raise ValueError(error_messages)
            except Exception as err:
                logger.error(err.__str__())
                raise ValueError(err.__str__())
        else:
            logger.error(f'Failed, {res.status_code}')
            print(res.text)
            raise ValueError(f'Failed when calling API update assignments, code {res.status_code}')
    
    def put_request(self, url, payload):
        now = datetime.now()
        res = self.request('PUT', url, json=payload)
        entity = str(url).split('/')[-1]

        try:
            json_res = res.json()
            ErrorLevel = json_res['ErrorReport']['Details'][0]['ErrorLevel']
            ErrorType = json_res['ErrorReport']['Details'][0]['ErrorType']
            Messages = str(json_res['ErrorReport']
                           ['Details'][0]['Messages'][0]['ErrorDescription'])
            if ErrorLevel == ErrorType == 0:  # update success
                logger.info(f'### Updated client\'s {entity}')
                client_id = json_res['ErrorReport']['Details'][0]['ClientId']
                client_guid = json_res['ErrorReport']['Details'][0]['Guid']

                # logger.info(f'### Creating Client Note to keep track on the {entity}\'s changes')
            else:
                msg = json_res['ErrorReport']['Details'][0]['Messages'][0]['ErrorDescription']
                logger.warning(msg)
                if msg == 'No change detected':
                    logger.info(msg + f" on Client's {entity} data")
        except Exception as err:
            logger.exception(
                f'### Error when updating client\'s {entity} data')
            logger.error(res.text)
        return res

    def update_client_phone(self,client_id, client_subid ,phone_number:str):
        logger.info(f'Assigning phone number "{phone_number}" to CCH Client "{client_id}.{client_subid}" Business Phone')
        payload = {
            "ClientId": client_id,
            "ClientSubordinateId": client_subid,
            "ClientPhone": [
                {
                    "IsNew": True,
                    "Number": phone_number,
                    "PhoneType": "Business",
                    "IsPrimary": True,
                     "EmployeePlanSubEntityTypeCd": "SPNSR"
                }
            ]
        }
        res = self.put_request('https://api.cchaxcess.com/api/ClientService/v1.0/Client/Phone', payload=payload)
    def update_client_email(self, client_id , client_subid, email_address:str):
        logger.info(f'Assigning Email "{email_address}" to CCH Client "{client_id}.{client_subid}" Business Email')
        payload = {
            "ClientId": client_id,
            "ClientSubordinateId": client_subid,
            "ClientEmail": [
                {
                    "IsNew": True,
                    "EmailAddress": email_address,
                    "EmailType": "Business",
                    "Status": True,
                    "IsPrimary": True,
                    "EmployeePlanSubEntityTypeCd": "SPNSR"
                }
            ]
        }
        res = self.put_request('https://api.cchaxcess.com/api/ClientService/v1.0/Client/Email', payload=payload)
    def update_client_address(self, client_id, client_subid, address:dict):
        logger.info(f'Assigning Address "{address}" to CCH Client "{client_id}.{client_subid}" Business Email')
        payload = {
            "ClientAddress": [{
                "IsNew": True,
                "AddressLine1": str(address.get('street', '')).replace('\r\n', ', ').replace('\n', ', '),
                "AddressLine2": "",
                "AddressLine3": "",
                "City": address.get('city',''),
                "Country": address.get('countryCode',''),
                "PostalCode": address.get('postalCode',''),
                "StateOrRegion": address.get('state',''),
                "AddressType": 'Business',
                "IsMailingAddress": True,
                "IsPrimary": True,
                "StateCode": address.get('stateCode',''),
                "CountryName": address.get('country',''),
                "EmployeePlanSubEntityTypeCd": "SPNSR"
            }],
            "ClientId": client_id,
            "ClientSubordinateId": client_subid
        }
        res = self.put_request('https://api.cchaxcess.com/api/ClientService/v1.0/Client/Address', payload)
            

    def create_client_note(self, payload):
        url = 'https://api.cchaxcess.com/api/ClientNoteService/v1.0/ClientNote'
        res = self.request('post', url, json=payload)
        if res.status_code == 200:
            json_res = res.json()
            ErrorLevel = json_res['ErrorReport']['Details'][0]['ErrorLevel']
            ErrorType = json_res['ErrorReport']['Details'][0]['ErrorType']
            Messages = str(json_res['ErrorReport']['Details'][0]['Messages'])
            if ErrorLevel == ErrorType == 0:  # update success
                logger.info('Created the client note.')
                return True
            else:
                logger.warning('Error (200) when Creating Sales Credit Client Note')
                logger.warning(Messages)
        else:
            logger.warning('Error (400) when Creating Sales Credit Client Note')
            logger.warning(res.text)

    def get_client_details(self, client_id, subid) -> list[dict]:
        url = f'https://api.cchaxcess.com/api/ClientService/v1.0/Client?id={client_id}&subid={subid}'
        res = self.request('get', url)
        if res.status_code == 200:
            try:
                data = res.json()
                data['client_url'] = self.CLIENT_TYPE_CODE_URL.get(data.pop('ClientTypeCode'), None)
                data['client_status'] = data.pop('ClientStatusCode')
                data.pop('ClientClassCd')
                data.pop('TimeStampString')
                return data
            except Exception as err:
                raise CCH_ClientNotFound(f'Existing Client Not Found (ID: {client_id}.{subid})')
        else:
            logger.error(f"{res.status_code} {res.text}")
            raise CCH_ClientNotFound(f'Existing Client Not Found (ID: {client_id}.{subid})')
    def get_client_details_by_guid(self, client_guid) -> dict:
        url = f'https://api.cchaxcess.com/api/ClientService/v1.0/Client/ClientGuid/{client_guid}'
        res = self.request('get', url)
        if res.status_code == 200:
            try:
                data = res.json()
                type_code = data.pop('ClientTypeCode')
                data['client_url'] = self.CLIENT_TYPE_CODE_URL.get(type_code, None)
                data['client_type'] = ClientTypeResponse(type_code).name
                data['client_status'] = data.pop('ClientStatusCode')
                data.pop('ClientClassCd')
                data.pop('TimeStampString')
                return data
            except Exception as err:
                logger.error(f"Not found {client_guid}")
                return None
        else:
            print("Failed when gathering client details")
            print(res.status_code, res.text)
            return None
    def get_client_address_list(self, client_id, sub_id):
        url = f"https://api.cchaxcess.com/api/ClientService/v1.0/Client/{client_id}/{sub_id}/AddressList"
        res = self.request("GET", url)
        try:
            data = res.json()
            acpt_keys = ['AddressLine1', 'AddressLine2', 'AddressLine3', 'City', 'Country', 'PostalCode',
                        'StateOrRegion', 'AddressType', 'IsMailingAddress', 'IsPrimary', 'StateCode', 'CountryName', 'EmployeePlanSubEntityTypeCd', 'AptOrSuiteNo']
            for addr in data:
                for key in list(addr.keys()):
                    if key not in acpt_keys:
                        del addr[key]

            return data
        except:
            return []
    def get_client_address(self,client_id, sub_id, addr_type='Business'):
        cch_client_address = self.get_client_address_list(client_id, sub_id)
        cch_business_address = [addr for addr in cch_client_address if addr['AddressType'] == addr_type]
        if cch_business_address:
            return cch_business_address[0]
        return {}

    def get_client_phone_list(self, client_id, sub_id):
        url = f"https://api.cchaxcess.com/api/ClientService/v1.0/Client/{client_id}/{sub_id}/PhoneList"
        res = self.request("GET", url)
        try:

            data = res.json()
            acpt_keys = ['Number', 'PhoneType', 'CountryCode',
                        'Extension', 'IsSIPNumber', 'IsPrimary']
            for phone in data:
                for key in list(phone.keys()):
                    if key not in acpt_keys:
                        del phone[key]

            return data
        except:
            return []
    def get_client_phone(self,client_id, sub_id, phone_type='Business'):
        cch_client_phone = self.get_client_phone_list(client_id, sub_id)
        cch_business_phone = [phone for phone in cch_client_phone if phone['PhoneType'] == phone_type]
        if cch_business_phone:
            return cch_business_phone[0]
        return {}
    def get_client_email_list(self, client_id, sub_id):
        url = f"https://api.cchaxcess.com/api/ClientService/v1.0/Client/{client_id}/{sub_id}/EmailList"
        res = self.request("GET", url)
        try:

            data = res.json()
            acpt_keys = ['EmailAddress', 'EmailType', 'Status',
                        'EmployeePlanSubEntityTypeCd', 'IsPrimary']
            for email in data:
                for key in list(email.keys()):
                    if key not in acpt_keys:
                        del email[key]

            return data
        except:
            return []
    def get_client_email(self,client_id, sub_id, email_type='Business'):
        cch_client_email = self.get_client_email_list(client_id, sub_id)
        cch_business_email = [email for email in cch_client_email if email['EmailType'] == email_type]
        if cch_business_email:
            return cch_business_email[0]
        return {}
    
    def update_client(self,  update_dict, client_guid=None, client_type=None,sf_product=None, include_fields:list=['OfficeName', 'ClientSortName']):
        "return old, new"
        client_details = self.get_client_details_by_guid(client_guid)
        _old = client_details.copy()
        history_dict= {}
        if sf_product:
            history_dict = {
                'product_id' : sf_product.pk,
                'client_idsubid': sf_product.practice_code,
                'opportunity_id': sf_product.opportunity.pk,
                'account_id': sf_product.opportunity.account.pk,
            }
        if not client_details:
            logger.error(f'Can not find client {client_guid}')
            return {}, {}
        url = client_details.pop('client_url', None)
        client_details.update(update_dict)
        client_details = transform_to_fit_client_type(client_type, client_details, cch_api=self)
        payload = [
            client_details
        ]
        res = self.put_request(url, payload)
        if res.status_code == 200:
            changed_fields = UpdateHistory.compare_dict(_old, client_details, include_fields)
            for c_field in changed_fields:
                ins = UpdateHistory(**history_dict)
                ins.set_field_value(c_field, _old.get(c_field, ''), client_details.get(c_field, ''))
                ins.save()
            return _old, client_details
        else:
            logger.error(f'Failed to update client {client_guid}')
            logger.error(res.text)
            return _old, {}
        
    def base_update_client(self,  update_dict, client_guid=None, client_type=None,sf_product=None, include_fields:list=['OfficeName', 'ClientSortName']):
        "return old, new"
        client_details = self.get_client_details_by_guid(client_guid)
        _old = client_details.copy()
        history_dict= {}
        if sf_product:
            history_dict = {
                'product_id' : sf_product.pk,
                'client_idsubid': sf_product.practice_code,
                'opportunity_id': sf_product.opportunity.pk,
                'account_id': sf_product.opportunity.account.pk,
            }
        if not client_details:
            logger.error(f'Can not find client {client_guid}')
            return {}, {}
        url = client_details.pop('client_url', None)
        client_details.update(update_dict)
        payload = [
            client_details
        ]
        res = self.put_request(url, payload)
        if res.status_code == 200:
            changed_fields = UpdateHistory.compare_dict(_old, client_details, include_fields)
            for c_field in changed_fields:
                ins = UpdateHistory(**history_dict)
                ins.set_field_value(c_field, _old.get(c_field, ''), client_details.get(c_field, ''))
                ins.save()
            return _old, client_details
        else:
            logger.error(f'Failed to update client {client_guid}')
            logger.error(res.text)
            raise Exception('Failed To Update Client Data')
        
    def get_line_of_business_lookup(self):
        url = 'https://api.cchaxcess.com/api/FirmService/v1.0/Firm/FirmLineOfBusiness'
        res = self.request('get', url)
        if res.status_code == 200:
            try:
                data = res.json()
                return {d['Name']: d['FirmLineofBusinessGUID'] for d in data}
            except Exception as err:
                logger.error(err)
        raise Exception('Failed to get Line of Business Lookup')

